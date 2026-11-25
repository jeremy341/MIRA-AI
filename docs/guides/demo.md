# Conveyor demo

The demo makes a synthetic video from the repository's sample photos. It is useful for checking the detection-to-sorting path without a camera or actuator.

## Generate and replay

From the repository root:

```console
python scripts/make_conveyor_demo.py conveyor.mp4
mira sort conveyor.mp4 --policy examples/policy.yaml --driver simulated --stride 8 --log sort.jsonl --report sort-report.json
```

The generator uses the first five photos in `website/static/figures` by default. It resizes each whole photo to 260 by 195 pixels and slides the rectangular photos from left to right over a flat gray belt. The default video is 960 by 540 at 25 frames per second and contains 363 frames. It is not a camera recording and the photos are not cut-out waste objects on a real belt.

One replay with the bundled EXP-019 model and default policy produced:

```text
Frames processed: 46
Objects decided:  9 (rejected: 6)
  bin_2      3
  reject     6
  rejected: low confidence x6
Commands sent:    9 (failed: 0, dropped: 0)
The driver is simulated: nothing was moved. Counts show what would have been sorted.
```

The source video had 363 frames. `--stride 8` sampled 46 of them. The output says the engine sent 9 commands to its simulated driver after making 9 decisions. Six decisions used the `reject` bin because the winning class confidence was below the policy threshold. The three other decisions selected `bin_2`. None of these counts is a ground-truth accuracy measurement.

## Why the scores are lower on the belt

The detector was trained and validated on waste photos with tabletop backgrounds. The demo places each entire photo as a rectangle over a flat gray background and changes its scale and surrounding context. Those image statistics differ from both the training photos and a real conveyor. This domain gap can lower the model confidence and change the predicted class, even though the same source photo may score higher when passed directly to `mira detect`.

The confidence field is a model score, not a calibrated probability that the label is correct. The demo is a plumbing check for video input, tracking, policy thresholds, logging, reporting, and the simulated driver. It does not measure accuracy, speed on a Raspberry Pi, camera performance, or physical sorting.
