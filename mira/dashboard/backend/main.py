# Fast Api server for MIRA Dashboard

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from mira.dashboard.backend.camera_service import CameraService, ImageDetectionUnavailableError
from mira.dashboard.backend.command_service import DashboardCommandService
from mira.dashboard.backend import v1
from mira.dashboard.backend.models import CameraConfig, ModelConfig
from mira.dashboard.backend.websocket_handler import WebSocketHandler

camera_service = CameraService()
command_service = DashboardCommandService(camera_service)
websocket_handler = WebSocketHandler(camera_service)


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("MIRA Control Center starting up...")
    camera_service._loop = asyncio.get_running_loop()
    websocket_handler._loop = asyncio.get_running_loop()
    await websocket_handler.start()
    await v1.startup()
    yield
    await v1.shutdown()
    print("Shutting down MIRA Control Center...")
    await websocket_handler.stop()
    await camera_service.shutdown()


app = FastAPI(
    title="MIRA Control Center API",
    description="Control interface for MIRA recycling sorting system",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8000", "http://127.0.0.1:8000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(v1.api_router, prefix="/api/v1")
app.include_router(v1.ws_router, prefix="/ws/v1")

FRONTEND_DIR = Path(__file__).parent.parent / "frontend"
UI_DIST_DIR = FRONTEND_DIR / "dist"


def _new_ui_available() -> bool:
    """The Svelte UI is served when it has been built (and MIRA_DASHBOARD_UI is not set to legacy)."""
    return os.environ.get("MIRA_DASHBOARD_UI", "").lower() != "legacy" and (UI_DIST_DIR / "index.html").exists()


if (UI_DIST_DIR / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=UI_DIST_DIR / "assets"), name="ui-assets")


def _status_payload() -> dict:
    return {**camera_service.get_status_snapshot(), "timestamp": datetime.now(timezone.utc).isoformat()}


async def _set_camera(config: CameraConfig) -> tuple[bool, str]:
    result = await command_service.execute("set_camera_config", config.model_dump())
    return result.success, result.message


async def _set_model(config: ModelConfig) -> tuple[bool, str]:
    result = await command_service.execute("load_model", config.model_dump())
    return result.success, result.message


async def _start_stream() -> tuple[bool, str, list[str]]:
    result = await command_service.execute("start_stream", {})
    return result.success, result.message, list(result.missing)


async def _stop_stream() -> tuple[bool, str]:
    result = await command_service.execute("stop_stream", {})
    return result.success, result.message


def _statistics_payload(period: int) -> dict:
    if period < 1:
        raise HTTPException(status_code=400, detail="period must be a positive integer")
    if period > 86400:
        raise HTTPException(status_code=400, detail="period must not exceed 86400 seconds (24 hours)")

    stats = camera_service.get_statistics(period)
    stats_dict = stats.model_dump(mode="json")
    from mira.dashboard.backend.v1.routers.arm import get_accuracy_summary

    stats_dict["sorting_accuracy"] = get_accuracy_summary()["accuracy"]
    total = sum(stats.class_counts.values())
    if total and stats.avg_confidence:
        stats_dict["average_confidence"] = (
            sum(stats.avg_confidence.get(class_name, 0) * count for class_name, count in stats.class_counts.items())
            / total
        )
    else:
        stats_dict["average_confidence"] = None
    return {"statistics": stats_dict, "period_seconds": period}


def _history_payload(key: str, items) -> dict:
    return {
        key: [item.model_dump() for item in items],
        "count": len(items),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/", response_class=HTMLResponse)
async def root():
    # Serve the new Svelte dashboard when built, otherwise the legacy one
    if _new_ui_available():
        return FileResponse(UI_DIST_DIR / "index.html", media_type="text/html")
    return await legacy_dashboard()


@app.get("/legacy", response_class=HTMLResponse)
async def legacy_dashboard():
    dashboard_path = FRONTEND_DIR / "dashboard.html"
    if dashboard_path.exists():
        return FileResponse(dashboard_path, media_type="text/html")
    raise HTTPException(status_code=404, detail="Dashboard not found")


@app.get("/favicon.svg")
async def favicon():
    icon = UI_DIST_DIR / "favicon.svg"
    if icon.exists():
        return FileResponse(icon, media_type="image/svg+xml")
    raise HTTPException(status_code=404, detail="Not found")


@app.get("/dashboard.css")
async def dashboard_css():
    return FileResponse(FRONTEND_DIR / "dashboard.css", media_type="text/css")


@app.get("/dashboard.js")
async def dashboard_js():
    return FileResponse(FRONTEND_DIR / "dashboard.js", media_type="application/javascript")


@app.get("/api/status")
async def get_status():
    return _status_payload()


@app.get("/api/models")
async def get_models():
    models = camera_service.get_available_models()
    return {"models": models, "count": len(models), "timestamp": datetime.now(timezone.utc).isoformat()}


@app.post("/api/camera/initialize")
async def initialize_camera(config: CameraConfig):
    success, message = await _set_camera(config)

    if success:
        return {"success": True, "message": message, "config": config.model_dump()}
    raise HTTPException(status_code=409 if "Stop" in message else 500, detail=message)


@app.post("/api/model/load")
async def load_model(model_config: ModelConfig):
    success, message = await _set_model(model_config)

    if success:
        return {
            "success": True,
            "message": message,
            "config": model_config.model_dump(),
        }
    raise HTTPException(status_code=409 if "Stop" in message else 500, detail=message)


@app.post("/api/stream/start")
async def start_stream():
    success, message, missing = await _start_stream()
    if missing:
        raise HTTPException(
            status_code=409,
            detail={
                "message": message,
                "missing": missing,
            },
        )

    if success:
        return {
            "success": True,
            "status": camera_service.status.value,
            "message": message,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    raise HTTPException(
        status_code=500, detail="The stream could not be started. Check the camera connection and configuration."
    )


@app.post("/api/detect/image")
async def detect_image(request: Request, confidence: float = Query(0.55, ge=0.05, le=1)):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in {"image/jpeg", "image/png"}:
        raise HTTPException(status_code=415, detail="Choose a JPEG or PNG image.")

    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > 8 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Choose an image no larger than 8 MB.")
        payload.extend(chunk)

    try:
        return await camera_service.detect_image(bytes(payload), confidence)
    except ImageDetectionUnavailableError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/stream/stop")
async def stop_stream():
    stopped, message = await _stop_stream()
    if not stopped:
        raise HTTPException(status_code=500, detail=message)

    return {
        "success": True,
        "status": camera_service.status.value,
        "message": message,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/statistics")
async def get_statistics(period: int = 60):
    return _statistics_payload(period)


@app.get("/api/metrics/history")
async def get_metrics_history(limit: int = 100):
    if limit < 1 or limit > 1000:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 1000")
    history = camera_service.get_metrics_snapshot(limit)
    return _history_payload("metrics", history)


@app.get("/api/detections/recent")
async def get_recent_detections(limit: int = 50):
    if limit < 1 or limit > 1000:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 1000")
    detections = camera_service.get_detection_snapshot(limit)
    return _history_payload("detections", detections)


@app.websocket("/ws/video")
async def video_stream(websocket: WebSocket):
    await websocket.accept()
    await websocket_handler.handle_video_stream(websocket)


@app.websocket("/ws/control")
async def control_websocket(websocket: WebSocket):
    await websocket.accept()

    try:
        while True:
            data = await websocket.receive_json()

            command = data.get("command")
            params = data.get("params", {})

            if command in {"set_camera_config", "load_model", "start_stream", "stop_stream"}:
                result = await command_service.execute(command, params)
                await websocket.send_json(
                    {
                        "type": "response",
                        "command": result.command,
                        "success": result.success,
                        "message": result.message,
                        "missing": list(result.missing),
                    }
                )
            elif command == "get_status":
                await websocket.send_json({"type": "status", **_status_payload()})

            elif command == "get_statistics":
                period = params.get("period", 60)
                stats_payload = _statistics_payload(period)
                await websocket.send_json({"type": "statistics", **stats_payload, "period": period})

            else:
                await websocket.send_json({"type": "error", "message": f"Unknown command: {command}"})

    except WebSocketDisconnect:
        print("Control WebSocket disconnected")
    except Exception as e:
        print(f"Control WebSocket error: {e}")
        try:
            await websocket.send_json({"type": "error", "message": f"Error: {str(e)}"})
        except Exception:
            pass


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=False, log_level="info")
