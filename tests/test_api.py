"""The public Python API: Detector, Result, the ONNX decoding, the tracker and the model store."""

from __future__ import annotations

import csv
import io
import json

import numpy as np
import pytest

import mira
from mira import Detection, Detector, IouTracker, Result
from mira.backends.base import RawDetection
from mira.backends.onnx import decode, letterbox, nms, to_tensor
from mira.exceptions import MiraError, ModelError
from mira import model_store


class FakeBackend:
    names = ["glass", "metal", "paper", "plastic", "trash"]
    imgsz = 640

    def __init__(self, detections=None):
        self.detections = detections if detections is not None else [RawDetection(3, 0.9, (10, 20, 110, 220))]
        self.calls: list[tuple[float, float]] = []

    def predict(self, image_bgr, conf, iou):
        self.calls.append((conf, iou))
        return [d for d in self.detections if d.confidence >= conf]


@pytest.fixture
def detector(monkeypatch, tmp_path):
    model = tmp_path / "mira_exp019.onnx"
    model.write_bytes(b"x")
    backend = FakeBackend()
    monkeypatch.setattr("mira.detector.find_model", lambda name: model)
    monkeypatch.setattr("mira.detector.create_backend", lambda *a, **k: backend)
    instance = Detector("exp019", conf=0.3)
    instance.backend_for_test = backend
    return instance


def image(height=240, width=320):
    return np.full((height, width, 3), 127, dtype=np.uint8)


# --- Detector -------------------------------------------------------------------------------------------------


def test_detector_returns_a_result_with_names_and_counts(detector):
    result = detector(image())
    assert isinstance(result, Result)
    assert len(result) == 1
    only = result[0]
    assert (only.class_name, only.class_id) == ("plastic", 3)
    assert result.counts() == {"glass": 0, "metal": 0, "paper": 0, "plastic": 1, "trash": 0}
    assert result.image_shape == (240, 320)
    assert result.model == "mira_exp019.onnx"


def test_detector_uses_default_and_per_call_thresholds(detector):
    detector(image())
    detector(image(), conf=0.7, iou=0.2)
    assert detector.backend_for_test.calls == [(0.3, 0.45), (0.7, 0.2)]


def test_detector_rejects_bad_thresholds(monkeypatch):
    with pytest.raises(MiraError):
        Detector("exp019", conf=1.5)


def test_detector_accepts_lists_and_pil_like_images(detector):
    results = detector([image(), image()])
    assert isinstance(results, list) and len(results) == 2

    class Pil:
        size = (320, 240)

        def convert(self, mode):
            return np.zeros((240, 320, 3), dtype=np.uint8)

    assert len(detector(Pil())) == 1


def test_detector_reads_files_and_folders(detector, tmp_path):
    import cv2

    for name in ("a.png", "b.png"):
        cv2.imwrite(str(tmp_path / name), image())
    single = detector(tmp_path / "a.png")
    assert single.source.endswith("a.png")
    folder = detector(tmp_path)
    assert [r.source.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for r in folder] == ["a.png", "b.png"]
    with pytest.raises(MiraError):
        detector(tmp_path / "missing.png")


def test_detector_stream_over_a_folder_with_stride_and_tracking(detector, tmp_path):
    import cv2

    for index in range(4):
        cv2.imwrite(str(tmp_path / f"f{index}.png"), image())
    results = list(detector.stream(tmp_path, stride=2, track=True))
    assert [r.frame_index for r in results] == [0, 2]
    assert all(r[0].track_id == 1 for r in results)  # the same box in both frames keeps its id
    with pytest.raises(MiraError):
        list(detector.stream(tmp_path, stride=0))


def test_detector_stream_reads_a_video(detector, tmp_path):
    import cv2

    path = tmp_path / "clip.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 48))
    for _ in range(5):
        writer.write(np.zeros((48, 64, 3), dtype=np.uint8))
    writer.release()
    results = list(detector.stream(path, max_frames=3))
    assert [r.frame_index for r in results] == [0, 1, 2]


# --- Result ---------------------------------------------------------------------------------------------------


def make_result():
    detections = [
        Detection(3, "plastic", 0.9, (10, 20, 110, 220)),
        Detection(0, "glass", 0.4, (0, 0, 50, 50), track_id=7),
    ]
    return Result(detections, (240, 320), 12.3456, source="x.jpg", frame_index=4, model="m", image=image())


def test_result_json_and_csv_round_trip():
    result = make_result()
    data = json.loads(result.to_json())
    assert data["counts"]["plastic"] == 1 and data["image"] == {"width": 320, "height": 240}
    assert data["detections"][1]["track_id"] == 7
    rows = list(csv.DictReader(io.StringIO(result.to_csv())))
    assert [r["class_name"] for r in rows] == ["plastic", "glass"]
    assert rows[0]["frame_index"] == "4" and rows[1]["track_id"] == "7"
    assert result.to_csv(header=False).count("\n") == 2


def test_result_filter_and_plot_and_save(tmp_path):
    result = make_result()
    assert len(result.filter(min_confidence=0.5)) == 1
    assert [d.class_name for d in result.filter(classes=["glass"])] == ["glass"]
    drawn = result.plot()
    assert drawn.shape == (240, 320, 3) and not np.array_equal(drawn, result.image)
    saved = result.save(tmp_path / "out" / "annotated.jpg")
    assert saved.is_file()
    with pytest.raises(ValueError):
        Result([], (1, 1)).plot()


def test_detection_geometry():
    d = Detection(0, "glass", 0.5, (10, 20, 30, 60))
    assert (d.width, d.height, d.area, d.center) == (20, 40, 800, (20.0, 40.0))


# --- ONNX helpers ---------------------------------------------------------------------------------------------


def test_letterbox_keeps_aspect_ratio_and_reports_padding():
    padded, scale, (pad_x, pad_y) = letterbox(np.zeros((100, 200, 3), dtype=np.uint8), 640)
    assert padded.shape == (640, 640, 3)
    assert scale == pytest.approx(3.2) and pad_x == 0 and pad_y == pytest.approx(160)


def test_to_tensor_shape_and_range():
    tensor = to_tensor(np.full((8, 8, 3), 255, dtype=np.uint8))
    assert tensor.shape == (1, 3, 8, 8) and tensor.dtype == np.float32 and tensor.max() == 1.0


def test_nms_keeps_the_best_of_overlapping_boxes():
    boxes = np.array([[0, 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60]], dtype=np.float32)
    assert nms(boxes, np.array([0.5, 0.9, 0.7], dtype=np.float32), 0.45) == [1, 2]
    assert nms(np.zeros((0, 4)), np.zeros(0), 0.5) == []


def test_decode_scales_boxes_back_and_applies_class_aware_nms():
    # two anchors of class 1 on top of each other, one of class 2 on the same spot, one below the threshold
    output = np.zeros((1, 7, 4), dtype=np.float32)
    for anchor, (cx, cy, w, h, cls, score) in enumerate(
        [
            (320, 320, 100, 100, 1, 0.9),
            (322, 320, 100, 100, 1, 0.6),
            (320, 320, 100, 100, 2, 0.8),
            (50, 50, 10, 10, 0, 0.1),
        ]
    ):
        output[0, :4, anchor] = (cx, cy, w, h)
        output[0, 4 + cls, anchor] = score
    found = decode(output, conf=0.25, iou=0.45, scale=2.0, pad=(0.0, 0.0), image_shape=(640, 640))
    assert [(d.class_id, round(d.confidence, 2)) for d in found] == [(1, 0.9), (2, 0.8)]
    assert found[0].box == pytest.approx((135.0, 135.0, 185.0, 185.0))
    assert decode(output * 0, 0.25, 0.45, 1.0, (0, 0), (10, 10)) == []


# --- tracker --------------------------------------------------------------------------------------------------


def test_tracker_keeps_ids_and_does_not_mix_classes():
    tracker = IouTracker(iou_threshold=0.3, max_age=1)
    first = tracker.update(
        [Detection(0, "glass", 0.9, (0, 0, 10, 10)), Detection(1, "metal", 0.9, (100, 100, 110, 110))]
    )
    second = tracker.update(
        [Detection(1, "metal", 0.9, (101, 100, 111, 110)), Detection(0, "glass", 0.9, (1, 0, 11, 10))]
    )
    assert [d.track_id for d in first] == [1, 2]
    assert [d.track_id for d in second] == [2, 1]
    assert tracker.hits(1) == 2
    # the class does not matter by default, so a label that flips keeps the track; class_aware=True separates them
    flipped = tracker.update([Detection(3, "plastic", 0.9, (1, 0, 11, 10))])
    assert flipped[0].track_id == 1
    strict = IouTracker(class_aware=True)
    strict.update([Detection(0, "glass", 0.9, (0, 0, 10, 10))])
    assert strict.update([Detection(3, "plastic", 0.9, (0, 0, 10, 10))])[0].track_id == 2
    tracker.reset()
    assert tracker.update([Detection(0, "glass", 0.9, (0, 0, 10, 10))])[0].track_id == 3


def test_tracker_drops_tracks_after_max_age():
    tracker = IouTracker(max_age=1)
    tracker.update([Detection(0, "glass", 0.9, (0, 0, 10, 10))])
    tracker.update([])
    tracker.update([])
    assert tracker.update([Detection(0, "glass", 0.9, (0, 0, 10, 10))])[0].track_id == 2


def test_tracker_predicts_motion_to_match_a_small_fast_box():
    tracker = IouTracker(iou_threshold=0.3, max_age=2, min_hits=2)
    boxes = ((0, 0, 10, 10), (5, 0, 15, 10), (16, 0, 26, 10))

    tracked = [tracker.update([Detection(0, "glass", 0.9, box)])[0] for box in boxes]

    assert [d.track_id for d in tracked] == [1, 1, 1]
    assert tracker.hits(1) == 3
    assert tracker.confirmed(1)


def test_tracker_uses_low_confidence_detections_to_continue_tracks():
    tracker = IouTracker(min_hits=2)
    first = tracker.update([Detection(0, "glass", 0.9, (0, 0, 10, 10))])[0]
    second = tracker.update([Detection(0, "glass", 0.3, (5, 0, 15, 10))])[0]

    assert (first.track_id, second.track_id) == (1, 1)
    assert tracker.hits(1) == 2


def test_tracker_matches_high_confidence_detections_before_low_confidence_ones():
    tracker = IouTracker(min_hits=1)
    tracker.update([Detection(0, "glass", 0.9, (0, 0, 10, 10))])

    tracked = tracker.update(
        [
            Detection(0, "glass", 0.3, (3, 0, 13, 10)),
            Detection(0, "glass", 0.9, (8, 0, 18, 10)),
        ]
    )

    assert [d.track_id for d in tracked] == [2, 1]


def test_tracker_keeps_a_predicted_box_during_the_max_age_grace_period():
    tracker = IouTracker(max_age=2, min_hits=1)
    tracker.update([Detection(0, "glass", 0.9, (0, 0, 10, 10))])
    tracker.update([Detection(0, "glass", 0.9, (5, 0, 15, 10))])

    tracker.update([])

    assert tracker.predicted_box(1) == pytest.approx((10, 0, 20, 10))
    assert tracker.update([Detection(0, "glass", 0.9, (16, 0, 26, 10))])[0].track_id == 1


def test_tracker_confirms_after_min_hits_and_never_reuses_ids_after_reset():
    tracker = IouTracker(min_hits=2)
    first = tracker.update([Detection(0, "glass", 0.9, (0, 0, 10, 10))])[0]
    assert first.track_id == 1 and not tracker.confirmed(1)
    tracker.update([Detection(0, "glass", 0.9, (0, 0, 10, 10))])
    assert tracker.confirmed(1)

    tracker.reset()

    assert tracker.update([Detection(0, "glass", 0.9, (0, 0, 10, 10))])[0].track_id == 2
    assert not tracker.confirmed(1) and not tracker.confirmed(2)


# --- model store ----------------------------------------------------------------------------------------------


def test_normalize_name():
    for text in ("exp019", "EXP-019", "mira_exp019", "mira-exp019"):
        assert model_store.normalize_name(text) == "mira_exp019"
    assert model_store.normalize_name("exp019_int8_320.tflite") == "mira_exp019_int8_320.tflite"
    assert model_store.normalize_name("custom.pt") == "custom.pt"


def test_find_model_searches_the_user_folder_and_reports_what_exists(monkeypatch, tmp_path):
    monkeypatch.setenv("MIRA_MODELS_DIR", str(tmp_path))
    (tmp_path / "mira_exp123.onnx").write_bytes(b"x")
    assert model_store.find_model("exp123").name == "mira_exp123.onnx"
    names = {m.name for m in model_store.list_models()}
    assert "mira_exp123.onnx" in names and "mira_exp019.pt" in names
    with pytest.raises(ModelError) as info:
        model_store.find_model("exp999")
    assert "`mira pull <name>`" in str(info.value)


def test_pull_only_accepts_published_names(tmp_path):
    for bad in ("../evil.pt", "mira_exp19.pt", "something.onnx", "mira_exp019.exe"):
        with pytest.raises(ModelError):
            model_store.pull(bad, destination=tmp_path)


def test_pull_downloads_atomically_and_skips_existing(monkeypatch, tmp_path):
    class Response:
        headers = {"Content-Length": "5"}

        def __init__(self):
            self.parts = [b"abc", b"de", b""]

        def read(self, _size):
            return self.parts.pop(0)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    calls = []
    monkeypatch.setattr(
        model_store.urllib.request, "urlopen", lambda request, timeout: calls.append(request.full_url) or Response()
    )
    seen = []
    path = model_store.pull(
        "exp019_int8_320.tflite", destination=tmp_path, progress=lambda done, total: seen.append((done, total))
    )
    assert path.read_bytes() == b"abcde" and seen[-1] == (5, 5)
    assert calls == ["https://huggingface.co/Jeremy341/MIRA-AI/resolve/main/mira_exp019_int8_320.tflite"]
    assert model_store.pull("exp019_int8_320.tflite", destination=tmp_path) == path and len(calls) == 1
    assert not list(tmp_path.glob("*.part"))


def test_lazy_exports():
    assert mira.Detector is Detector and mira.Result is Result
    with pytest.raises(AttributeError):
        mira.does_not_exist  # noqa: B018
