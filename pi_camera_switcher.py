#!/usr/bin/env python3
"""
Display a live camera feed, switch to a local video on demand, and expose a
small webpage for live camera tuning.

Laptop testing:
  - Press "v" in the OpenCV window to toggle between camera and video.
  - Press "q" to quit.

Raspberry Pi:
  - Run with --gpio-pin PIN to use a physical switch.
  - Hostname/IP setup and Wi-Fi hotspot configuration are handled by the OS;
    this script serves the control webpage on 0.0.0.0.
"""

from __future__ import annotations

import argparse
import glob
import json
import logging
import os
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from flask import Flask, Response, jsonify, render_template_string, request


DEFAULT_CONTROLS = {
    "brightness": 0.0,
    "contrast": 0.0,
    "saturation": 64.0,
    "exposure": 333.0,
}

DEFAULT_CAPTURE = {
    "width": 1920,
    "height": 1080,
    "fps": 30,
}

DEFAULT_CURVE = {
    "black": 0,
    "shadows": 25,
    "midtones": 50,
    "highlights": 75,
    "white": 100,
}

DEFAULT_SETTINGS_FILE = Path("camera_settings.json")
VIDEO_EXTENSIONS = ("*.mp4", "*.mov", "*.avi", "*.mkv", "*.webm")

INDEX_HTML = """
<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Phases de la Lune</title>
  <style>
    :root { color-scheme: dark; font-family: system-ui, sans-serif; }
    body { margin: 2rem auto; max-width: 720px; padding: 0 1rem; background: #111; color: #eee; }
    h1 { font-size: 1.7rem; text-align: center; }
    label { display: grid; gap: .4rem; margin: 1.2rem 0; }
    input[type="range"] { width: 100%; }
    select { border: 0; border-radius: .35rem; padding: .55rem .7rem; background: #333; color: #eee; }
    .row { display: flex; align-items: baseline; justify-content: space-between; gap: 1rem; }
    .select-row { display: grid; grid-template-columns: 1fr 1fr; gap: .75rem; }
    .hidden { display: none; }
    .curve-graph { width: 100%; height: 180px; margin: .7rem 0 1rem; background: #050505; border: 1px solid #333; border-radius: .4rem; }
    .curve-note { color: #bbb; font-size: .9rem; line-height: 1.35; margin: .4rem 0 1rem; }
    button { border: 0; border-radius: .4rem; padding: .7rem 1rem; cursor: pointer; transition: background .15s, opacity .15s, transform .08s; }
    button:hover { background: #777; }
    button:active { transform: scale(.97); }
    button:disabled { cursor: wait; opacity: .65; }
    button.success { background: #2f8f46; color: white; }
    .actions { display: flex; flex-wrap: wrap; gap: .75rem; margin-top: 1.4rem; }
    .preview { width: 100%; max-height: 60vh; object-fit: contain; margin: 1rem 0 1.4rem; background: #000; }
    .moon-phases { margin: .3rem 0 1.2rem; font-size: 1.6rem; letter-spacing: .2rem; text-align: center; }
    .status { min-height: 1.4rem; margin-top: .9rem; color: #9fd4ff; }

    @media (max-width: 640px) {
      body { margin: .8rem auto; padding: 0 .75rem; }
      h1 { font-size: 1.35rem; margin: 0; }
      label { margin: .75rem 0; }
      button { flex: 1 1 100%; padding: .65rem .8rem; }
      .select-row { grid-template-columns: 1fr; gap: 0; }
      .curve-graph { height: 130px; }
      .actions { gap: .5rem; margin-top: .8rem; }
      .preview { max-height: 30vh; margin: .7rem 0 1rem; }
      .moon-phases { margin: .25rem 0 .75rem; font-size: 1.25rem; letter-spacing: .1rem; }
      .status { margin-top: .5rem; }
    }
  </style>
</head>
<body>
  <h1>Phases de la Lune</h1>
  <div class="moon-phases" aria-label="Phases de la lune">🌑 🌒 🌓 🌔 🌕 🌖 🌗 🌘 🌑</div>

  {% if stream_enabled %}
    <img class="preview" src="/stream.mjpg" alt="Flux vidéo en direct">
  {% endif %}

  <div id="mainControls">
    <label>
      <span class="row"><strong>Luminosité</strong><output id="brightnessValue"></output></span>
      <input id="brightness" type="range" min="-64" max="64" step="1">
    </label>

    <label>
      <span class="row"><strong>Contraste</strong><output id="contrastValue"></output></span>
      <input id="contrast" type="range" min="0" max="95" step="1">
    </label>

    <label>
      <span class="row"><strong>Saturation</strong><output id="saturationValue"></output></span>
      <input id="saturation" type="range" min="0" max="255" step="1">
    </label>

    <label>
      <span class="row"><strong>Exposition</strong><output id="exposureValue"></output></span>
      <input id="exposure" type="range" min="1" max="333" step="1">
    </label>

    <div class="select-row">
      <label>
        <strong>Résolution caméra</strong>
        <select id="resolution">
          <option value="1280x720">1280 × 720</option>
          <option value="1920x1080">1920 × 1080</option>
          <option value="3840x2160">3840 × 2160</option>
        </select>
      </label>

      <label>
        <strong>Images par seconde</strong>
        <select id="fps">
          <option value="15">15 fps</option>
          <option value="24">24 fps</option>
          <option value="30">30 fps</option>
        </select>
      </label>
    </div>

    <div class="actions">
      <button id="toggle">Basculer vidéo / caméra</button>
      <button id="curveOpen">Courbe</button>
      <button id="save">Enregistrer les réglages</button>
      <button id="reset">Réglages par défaut</button>
    </div>
  </div>

  <div id="curveControls" class="hidden">
    <svg class="curve-graph" viewBox="0 0 100 100" preserveAspectRatio="none" aria-label="Courbe de luminosité">
      <line x1="0" y1="100" x2="100" y2="0" stroke="#333" stroke-width="1" vector-effect="non-scaling-stroke"></line>
      <polyline id="curveLine" points="0,100 25,75 50,50 75,25 100,0" fill="none" stroke="#8ec8ff" stroke-width="2" vector-effect="non-scaling-stroke"></polyline>
    </svg>
    <p class="curve-note">La courbe s'applique uniquement au flux caméra, pas à la vidéo.</p>

    <label>
      <span class="row"><strong>Noirs</strong><output id="curveBlackValue"></output></span>
      <input id="curveBlack" type="range" min="0" max="100" step="1">
    </label>
    <label>
      <span class="row"><strong>Ombres</strong><output id="curveShadowsValue"></output></span>
      <input id="curveShadows" type="range" min="0" max="100" step="1">
    </label>
    <label>
      <span class="row"><strong>Tons moyens</strong><output id="curveMidtonesValue"></output></span>
      <input id="curveMidtones" type="range" min="0" max="100" step="1">
    </label>
    <label>
      <span class="row"><strong>Hautes lumières</strong><output id="curveHighlightsValue"></output></span>
      <input id="curveHighlights" type="range" min="0" max="100" step="1">
    </label>
    <label>
      <span class="row"><strong>Blancs</strong><output id="curveWhiteValue"></output></span>
      <input id="curveWhite" type="range" min="0" max="100" step="1">
    </label>

    <div class="actions">
      <button id="curveBack">Retour</button>
      <button id="curveReset">Réinitialiser la courbe</button>
    </div>
  </div>
  <div id="status" class="status" role="status" aria-live="polite"></div>

  <script>
    const controls = ["brightness", "contrast", "saturation", "exposure"];
    const curveControls = [
      ["black", "curveBlack"],
      ["shadows", "curveShadows"],
      ["midtones", "curveMidtones"],
      ["highlights", "curveHighlights"],
      ["white", "curveWhite"],
    ];
    const activeControls = new Set();
    const pendingControlTimers = {};
    let activeCurveControl = false;
    let activeCaptureControl = false;

    function setControl(name, value) {
      const input = document.getElementById(name);
      input.value = value;
      document.getElementById(`${name}Value`).value = Number(value).toFixed(2);
    }

    function setCapture(capture) {
      document.getElementById("resolution").value = `${capture.width}x${capture.height}`;
      document.getElementById("fps").value = String(capture.fps);
    }

    function setCurve(curve) {
      for (const [name, elementId] of curveControls) {
        const input = document.getElementById(elementId);
        const value = Number(curve[name]);
        input.value = value;
        document.getElementById(`${elementId}Value`).value = value.toFixed(0);
      }
      updateCurveGraph();
    }

    function readCurve() {
      const curve = {};
      for (const [name, elementId] of curveControls) {
        curve[name] = Number(document.getElementById(elementId).value);
      }
      return curve;
    }

    function updateCurveGraph() {
      const curve = readCurve();
      const points = [
        [0, 100 - curve.black],
        [25, 100 - curve.shadows],
        [50, 100 - curve.midtones],
        [75, 100 - curve.highlights],
        [100, 100 - curve.white],
      ];
      document.getElementById("curveLine").setAttribute(
        "points",
        points.map(([x, y]) => `${x},${y}`).join(" ")
      );
    }

    let statusTimer;
    function showStatus(message) {
      const status = document.getElementById("status");
      status.textContent = message;
      clearTimeout(statusTimer);
      statusTimer = setTimeout(() => {
        status.textContent = "";
      }, 1800);
    }

    async function runButtonAction(button, loadingText, doneText, action) {
      const originalText = button.textContent;
      button.disabled = true;
      button.textContent = loadingText;
      try {
        const result = await action();
        button.classList.add("success");
        showStatus(doneText);
        setTimeout(() => {
          button.classList.remove("success");
        }, 450);
        return result;
      } catch (error) {
        showStatus("Action échouée");
        throw error;
      } finally {
        button.disabled = false;
        button.textContent = originalText;
      }
    }

    async function loadState() {
      const res = await fetch("/api/state");
      const state = await res.json();
      for (const name of controls) {
        if (!activeControls.has(name)) {
          setControl(name, state.controls[name]);
        }
      }
      if (!activeCaptureControl && state.capture) {
        setCapture(state.capture);
      }
      if (!activeCurveControl && state.curve) {
        setCurve(state.curve);
      }
    }

    function updateControl(name, value) {
      setControl(name, value);
      clearTimeout(pendingControlTimers[name]);
      pendingControlTimers[name] = setTimeout(async () => {
        await fetch("/api/controls", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ [name]: Number(value) })
        });
      }, 120);
    }

    async function flushControl(name) {
      clearTimeout(pendingControlTimers[name]);
      await fetch("/api/controls", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ [name]: Number(document.getElementById(name).value) })
      });
    }

    async function flushVisibleControls() {
      const payload = {};
      for (const name of controls) {
        clearTimeout(pendingControlTimers[name]);
        payload[name] = Number(document.getElementById(name).value);
      }
      await fetch("/api/controls", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
    }

    async function updateCapture() {
      const [width, height] = document.getElementById("resolution").value.split("x").map(Number);
      const fps = Number(document.getElementById("fps").value);
      await fetch("/api/capture", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ width, height, fps })
      });
      showStatus("Mode caméra modifié");
    }

    async function updateCurve() {
      updateCurveGraph();
      await fetch("/api/curve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(readCurve())
      });
      showStatus("Courbe modifiée");
    }

    async function flushCurve() {
      await fetch("/api/curve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(readCurve())
      });
    }

    for (const name of controls) {
      const input = document.getElementById(name);
      input.addEventListener("pointerdown", () => activeControls.add(name));
      input.addEventListener("focus", () => activeControls.add(name));
      input.addEventListener("pointerup", async () => {
        await flushControl(name);
        activeControls.delete(name);
        loadState();
      });
      input.addEventListener("blur", async () => {
        await flushControl(name);
        activeControls.delete(name);
        loadState();
      });
      input.addEventListener("input", (event) => {
        updateControl(name, event.target.value);
      });
    }

    for (const name of ["resolution", "fps"]) {
      const input = document.getElementById(name);
      input.addEventListener("focus", () => activeCaptureControl = true);
      input.addEventListener("blur", () => activeCaptureControl = false);
      input.addEventListener("change", async () => {
        activeCaptureControl = false;
        await updateCapture();
        loadState();
      });
    }

    for (const [_name, elementId] of curveControls) {
      const input = document.getElementById(elementId);
      input.addEventListener("pointerdown", () => activeCurveControl = true);
      input.addEventListener("focus", () => activeCurveControl = true);
      input.addEventListener("input", () => updateCurveGraph());
      input.addEventListener("pointerup", async () => {
        await updateCurve();
        activeCurveControl = false;
        loadState();
      });
      input.addEventListener("blur", async () => {
        await updateCurve();
        activeCurveControl = false;
        loadState();
      });
    }

    document.getElementById("curveOpen").addEventListener("click", () => {
      document.getElementById("mainControls").classList.add("hidden");
      document.getElementById("curveControls").classList.remove("hidden");
      loadState();
    });

    document.getElementById("curveBack").addEventListener("click", () => {
      document.getElementById("curveControls").classList.add("hidden");
      document.getElementById("mainControls").classList.remove("hidden");
      loadState();
    });

    document.getElementById("curveReset").addEventListener("click", async () => {
      setCurve({ black: 0, shadows: 25, midtones: 50, highlights: 75, white: 100 });
      await updateCurve();
    });

    document.getElementById("toggle").addEventListener("click", async (event) => {
      await runButtonAction(event.currentTarget, "Changement...", "Flux modifié", async () => {
        await fetch("/api/toggle", { method: "POST" });
      });
    });

    document.getElementById("save").addEventListener("click", async (event) => {
      await runButtonAction(event.currentTarget, "Enregistrement...", "Réglages enregistrés", async () => {
        await flushVisibleControls();
        await flushCurve();
        await fetch("/api/save", { method: "POST" });
      });
    });

    document.getElementById("reset").addEventListener("click", async (event) => {
      await runButtonAction(event.currentTarget, "Réinitialisation...", "Réglages par défaut restaurés", async () => {
        const res = await fetch("/api/reset", { method: "POST" });
        const state = await res.json();
        for (const name of controls) {
          setControl(name, state.controls[name]);
        }
        if (state.curve) {
          setCurve(state.curve);
        }
      });
    });

    loadState();
    setInterval(loadState, 750);
  </script>
</body>
</html>
"""


@dataclass
class SharedState:
    controls: dict[str, float] = field(default_factory=lambda: DEFAULT_CONTROLS.copy())
    capture: dict[str, int] = field(default_factory=lambda: DEFAULT_CAPTURE.copy())
    curve: dict[str, int] = field(default_factory=lambda: DEFAULT_CURVE.copy())
    settings_file: Path = DEFAULT_SETTINGS_FILE
    show_video: bool = False
    running: bool = True
    lock: threading.Lock = field(default_factory=threading.Lock)

    def snapshot(self) -> dict[str, object]:
        with self.lock:
            return {
                "controls": self.controls.copy(),
                "capture": self.capture.copy(),
                "curve": self.curve.copy(),
                "show_video": self.show_video,
                "running": self.running,
            }

    def update_controls(self, updates: dict[str, float]) -> dict[str, float]:
        with self.lock:
            for name, value in updates.items():
                if name in self.controls:
                    self.controls[name] = float(value)
            return self.controls.copy()

    def update_capture(self, updates: dict[str, int]) -> dict[str, int]:
        with self.lock:
            width = int(updates.get("width", self.capture["width"]))
            height = int(updates.get("height", self.capture["height"]))
            fps = int(updates.get("fps", self.capture["fps"]))
            self.capture = {
                "width": width,
                "height": height,
                "fps": fps,
            }
            return self.capture.copy()

    def update_curve(self, updates: dict[str, int]) -> dict[str, int]:
        with self.lock:
            curve = self.curve.copy()
            for name in DEFAULT_CURVE:
                if name in updates:
                    curve[name] = max(0, min(100, int(updates[name])))
            self.curve = curve
            return self.curve.copy()

    def reset_controls(self) -> dict[str, float]:
        with self.lock:
            self.controls = DEFAULT_CONTROLS.copy()
            return self.controls.copy()

    def save_controls(self) -> Path:
        with self.lock:
            controls = self.controls.copy()
            capture = self.capture.copy()
            curve = self.curve.copy()
            settings_file = self.settings_file

        settings_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_file = settings_file.with_suffix(settings_file.suffix + ".tmp")
        tmp_file.write_text(
            json.dumps({"controls": controls, "capture": capture, "curve": curve}, indent=2) + "\n",
            encoding="utf-8",
        )
        tmp_file.replace(settings_file)
        return settings_file

    def toggle_video(self) -> bool:
        with self.lock:
            self.show_video = not self.show_video
            return self.show_video

    def set_video(self, enabled: bool) -> None:
        with self.lock:
            self.show_video = enabled

    def stop(self) -> None:
        with self.lock:
            self.running = False


def build_app(state: SharedState, display: object) -> Flask:
    app = Flask(__name__)

    @app.get("/")
    def index() -> str:
        return render_template_string(INDEX_HTML, stream_enabled=hasattr(display, "mjpeg_stream"))

    @app.get("/api/state")
    def api_state():
        return jsonify(state.snapshot())

    @app.post("/api/controls")
    def api_controls():
        payload = request.get_json(force=True, silent=True) or {}
        controls = state.update_controls(payload)
        display.apply_camera_controls()
        return jsonify({"controls": controls})

    @app.post("/api/capture")
    def api_capture():
        payload = request.get_json(force=True, silent=True) or {}
        capture = state.update_capture(payload)
        if hasattr(display, "update_capture"):
            display.update_capture(capture)
        return jsonify({"capture": capture})

    @app.post("/api/curve")
    def api_curve():
        payload = request.get_json(force=True, silent=True) or {}
        curve = state.update_curve(payload)
        if hasattr(display, "update_curve"):
            display.update_curve(curve)
        return jsonify({"curve": curve})

    @app.post("/api/toggle")
    def api_toggle():
        return jsonify({"show_video": state.toggle_video()})

    @app.post("/api/reset")
    def api_reset():
        controls = state.reset_controls()
        curve = state.update_curve(DEFAULT_CURVE)
        display.apply_camera_controls()
        if hasattr(display, "update_curve"):
            display.update_curve(curve)
        return jsonify({"controls": controls, "curve": curve})

    @app.post("/api/save")
    def api_save():
        settings_file = state.save_controls()
        return jsonify({"saved": True, "settings_file": str(settings_file)})

    @app.get("/stream.mjpg")
    def stream_mjpg():
        if not hasattr(display, "mjpeg_stream"):
            return Response("Streaming is only available with --display-backend web or both.\n", status=404)
        return Response(
            display.mjpeg_stream(),
            mimetype="multipart/x-mixed-replace; boundary=frame",
        )

    return app


def find_first_video(videos_dir: Path) -> Optional[Path]:
    matches: list[str] = []
    for pattern in VIDEO_EXTENSIONS:
        matches.extend(glob.glob(str(videos_dir / pattern)))
    return Path(sorted(matches)[0]) if matches else None


def apply_v4l2_controls(camera_index: int, controls: dict[str, float]) -> bool:
    device = Path(f"/dev/video{camera_index}")
    if not device.exists() or shutil.which("v4l2-ctl") is None:
        return False

    control_values = {
        "auto_exposure": 1,
        "brightness": int(controls["brightness"]),
        "contrast": int(controls["contrast"]),
        "saturation": int(controls["saturation"]),
        "exposure_time_absolute": int(controls["exposure"]),
    }
    control_arg = ",".join(f"{name}={value}" for name, value in control_values.items())
    result = subprocess.run(
        ["v4l2-ctl", f"--device={device}", f"--set-ctrl={control_arg}"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        logging.debug("v4l2-ctl controls failed: %s", result.stderr.strip())
        return False
    return True


def load_saved_settings(settings_file: Path) -> tuple[dict[str, float], dict[str, int], dict[str, int]]:
    controls = DEFAULT_CONTROLS.copy()
    capture: dict[str, int] = {}
    curve = DEFAULT_CURVE.copy()
    if not settings_file.exists():
        return controls, capture, curve

    try:
        payload = json.loads(settings_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logging.warning("Could not load settings from %s: %s", settings_file, exc)
        return controls, capture, curve

    saved_controls = payload.get("controls", payload)
    if not isinstance(saved_controls, dict):
        logging.warning("Ignoring settings file %s because it has no controls object.", settings_file)
        return controls, capture, curve

    for name in controls:
        if name in saved_controls:
            try:
                controls[name] = float(saved_controls[name])
            except (TypeError, ValueError):
                logging.warning("Ignoring invalid saved value for %s.", name)

    saved_capture = payload.get("capture", {})
    if isinstance(saved_capture, dict):
        for name in DEFAULT_CAPTURE:
            if name in saved_capture:
                try:
                    capture[name] = int(saved_capture[name])
                except (TypeError, ValueError):
                    logging.warning("Ignoring invalid saved capture value for %s.", name)

    saved_curve = payload.get("curve", {})
    if isinstance(saved_curve, dict):
        for name in curve:
            if name in saved_curve:
                try:
                    curve[name] = max(0, min(100, int(saved_curve[name])))
                except (TypeError, ValueError):
                    logging.warning("Ignoring invalid saved curve value for %s.", name)

    logging.info("Loaded camera settings from %s.", settings_file)
    return controls, capture, curve


class FFplaySwitcher:
    def __init__(
        self,
        state: SharedState,
        camera_index: int,
        videos_dir: Path,
        width: int,
        height: int,
        fps: int,
        fullscreen: bool,
    ) -> None:
        if shutil.which("ffplay") is None:
            raise RuntimeError("ffplay is required for --display-backend ffplay")

        self.state = state
        self.camera_index = camera_index
        self.videos_dir = videos_dir
        self.width = width
        self.height = height
        self.fps = fps
        self.fullscreen = fullscreen
        self.video_path = find_first_video(videos_dir)
        if self.video_path is None:
            logging.warning("No video found in %s.", videos_dir)
        else:
            logging.info("Using alternate video: %s", self.video_path)
        self.process: Optional[subprocess.Popen[bytes]] = None
        self.current_mode: Optional[str] = None
        self.apply_camera_controls()

    def apply_camera_controls(self) -> None:
        controls = self.state.snapshot()["controls"]
        if isinstance(controls, dict):
            apply_v4l2_controls(self.camera_index, controls)

    def update_capture(self, capture: dict[str, int]) -> None:
        self.width = int(capture["width"])
        self.height = int(capture["height"])
        self.fps = int(capture["fps"])
        self.current_mode = None

    def _camera_command(self) -> list[str]:
        command = [
            "ffplay",
            "-hide_banner",
            "-loglevel",
            "warning",
            "-noborder",
            "-fflags",
            "nobuffer",
            "-flags",
            "low_delay",
            "-framedrop",
            "-f",
            "v4l2",
            "-input_format",
            "mjpeg",
            "-video_size",
            f"{self.width}x{self.height}",
            "-framerate",
            str(self.fps),
        ]
        if self.fullscreen:
            command.append("-fs")
        command.append(f"/dev/video{self.camera_index}")
        return command

    def _video_command(self) -> list[str]:
        if self.video_path is None:
            return self._camera_command()

        command = [
            "ffplay",
            "-hide_banner",
            "-loglevel",
            "warning",
            "-loop",
            "0",
        ]
        if self.fullscreen:
            command.append("-fs")
        command.append(str(self.video_path))
        return command

    def _start_mode(self, mode: str) -> None:
        self._stop_process()
        command = self._video_command() if mode == "video" else self._camera_command()
        logging.info("Starting %s display with ffplay.", mode)
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.current_mode = mode

    def _stop_process(self) -> None:
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2)
        self.process = None

    def frame_loop(self) -> None:
        logging.info("Using ffplay display backend. Toggle from the webpage; press Ctrl+C to quit.")
        try:
            while self.state.snapshot()["running"]:
                show_video = bool(self.state.snapshot()["show_video"])
                desired_mode = "video" if show_video else "camera"
                if desired_mode != self.current_mode:
                    self._start_mode(desired_mode)
                elif self.process is not None and self.process.poll() is not None:
                    logging.warning("ffplay exited; restarting %s display.", desired_mode)
                    self._start_mode(desired_mode)
                time.sleep(0.1)
        finally:
            self.release()

    def release(self) -> None:
        self._stop_process()


class WebStreamSwitcher:
    def __init__(
        self,
        state: SharedState,
        camera_index: int,
        videos_dir: Path,
        width: int,
        height: int,
        fps: int,
    ) -> None:
        if shutil.which("ffmpeg") is None:
            raise RuntimeError("ffmpeg is required for --display-backend web")

        self.state = state
        self.camera_index = camera_index
        self.videos_dir = videos_dir
        self.width = width
        self.height = height
        self.fps = fps
        self.video_path = find_first_video(videos_dir)
        if self.video_path is None:
            logging.warning("No video found in %s.", videos_dir)
        else:
            logging.info("Using alternate video: %s", self.video_path)
        self.apply_camera_controls()

    def apply_camera_controls(self) -> None:
        controls = self.state.snapshot()["controls"]
        if isinstance(controls, dict):
            apply_v4l2_controls(self.camera_index, controls)

    def _curve_filter(self) -> Optional[str]:
        curve = self.state.snapshot().get("curve")
        if not isinstance(curve, dict):
            return None
        if all(int(curve[name]) == DEFAULT_CURVE[name] for name in DEFAULT_CURVE):
            return None

        points = [
            (0.0, int(curve["black"]) / 100),
            (0.25, int(curve["shadows"]) / 100),
            (0.5, int(curve["midtones"]) / 100),
            (0.75, int(curve["highlights"]) / 100),
            (1.0, int(curve["white"]) / 100),
        ]
        point_text = " ".join(f"{x:.2f}/{y:.2f}" for x, y in points)
        return f"curves=all='{point_text}'"

    def update_curve(self, _curve: dict[str, int]) -> None:
        pass

    def update_capture(self, capture: dict[str, int]) -> None:
        self.width = int(capture["width"])
        self.height = int(capture["height"])
        self.fps = int(capture["fps"])

    def _camera_command(self) -> list[str]:
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-fflags",
            "nobuffer",
            "-flags",
            "low_delay",
            "-f",
            "v4l2",
            "-input_format",
            "mjpeg",
            "-video_size",
            f"{self.width}x{self.height}",
            "-framerate",
            str(self.fps),
            "-i",
            f"/dev/video{self.camera_index}",
            "-an",
        ]
        curve_filter = self._curve_filter()
        if curve_filter is None:
            return command + [
                "-c:v",
                "copy",
                "-f",
                "mjpeg",
                "pipe:1",
            ]

        return command + [
            "-vf",
            curve_filter,
            "-q:v",
            "5",
            "-f",
            "mjpeg",
            "pipe:1",
        ]

    def _video_command(self) -> list[str]:
        if self.video_path is None:
            return self._camera_command()

        # No scaling, curves, or other filters on video files.
        return [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-probesize",
            "32",
            "-analyzeduration",
            "0",
            "-stream_loop",
            "-1",
            "-re",
            "-i",
            str(self.video_path),
            "-an",
            "-c:v",
            "mjpeg",
            "-q:v",
            "5",
            "-f",
            "mjpeg",
            "pipe:1",
        ]

    def _start_process(self, mode: str) -> subprocess.Popen[bytes]:
        command = self._video_command() if mode == "video" else self._camera_command()
        logging.info("Starting %s web stream with ffmpeg.", mode)
        return subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )

    def mjpeg_stream(self):
        process: Optional[subprocess.Popen[bytes]] = None
        mode: Optional[str] = None
        buffer = b""
        try:
            while self.state.snapshot()["running"]:
                desired_mode = "video" if self.state.snapshot()["show_video"] else "camera"
                if process is None or process.poll() is not None or desired_mode != mode:
                    if process is not None and process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            process.kill()
                    process = self._start_process(desired_mode)
                    mode = desired_mode
                    buffer = b""

                if process.stdout is None:
                    break

                chunk = process.stdout.read(65536)
                if not chunk:
                    time.sleep(0.05)
                    continue

                buffer += chunk
                while True:
                    start = buffer.find(b"\xff\xd8")
                    end = buffer.find(b"\xff\xd9", start + 2)
                    if start == -1 or end == -1:
                        if start > 0:
                            buffer = buffer[start:]
                        break

                    frame = buffer[start : end + 2]
                    buffer = buffer[end + 2 :]
                    yield (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n"
                        + f"Content-Length: {len(frame)}\r\n\r\n".encode("ascii")
                        + frame
                        + b"\r\n"
                    )
        finally:
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()

    def frame_loop(self) -> None:
        logging.info("Using web display backend. Open the webpage to view the feed.")
        while self.state.snapshot()["running"]:
            time.sleep(0.2)

    def release(self) -> None:
        pass


class FFplayWebSwitcher(WebStreamSwitcher):
    def __init__(
        self,
        state: SharedState,
        camera_index: int,
        videos_dir: Path,
        width: int,
        height: int,
        fps: int,
        fullscreen: bool,
        web_fps: int,
    ) -> None:
        if shutil.which("ffplay") is None:
            raise RuntimeError("ffplay is required for --display-backend both")
        super().__init__(state, camera_index, videos_dir, width, height, fps)
        self.fullscreen = fullscreen
        self.web_interval = 1.0 / max(web_fps, 1)
        self.latest_frame: Optional[bytes] = None
        self.frame_condition = threading.Condition()
        self.source_process: Optional[subprocess.Popen[bytes]] = None
        self.ffplay_process: Optional[subprocess.Popen[bytes]] = None
        self.current_mode: Optional[str] = None
        self.last_good_capture = {
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
        }
        self.source_started_at = 0.0
        self.source_restart_count = 0
        self.direct_video_playback = False

    def _direct_video_ffplay_command(self) -> list[str]:
        if self.video_path is None:
            return self._ffplay_command()

        command = [
            "ffplay",
            "-hide_banner",
            "-loglevel",
            "warning",
            "-noborder",
            "-loop",
            "0",
        ]
        if self.fullscreen:
            command.append("-fs")
        command.append(str(self.video_path))
        return command

    def _ffplay_command(self) -> list[str]:
        command = [
            "ffplay",
            "-hide_banner",
            "-loglevel",
            "warning",
            "-fflags",
            "nobuffer",
            "-flags",
            "low_delay",
            "-framedrop",
            "-f",
            "mjpeg",
            "-framerate",
            str(self.fps),
        ]
        if self.fullscreen:
            command.append("-fs")
        command.append("pipe:0")
        return command

    def _start_mode(self, mode: str) -> None:
        self._stop_source_process()
        if mode == "video" and self.video_path is not None:
            self._stop_ffplay()
            self.direct_video_playback = True
            logging.info("Playing video directly with ffplay (no camera filters).")
            self.ffplay_process = subprocess.Popen(
                self._direct_video_ffplay_command(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self.current_mode = "video"
            return

        self.direct_video_playback = False
        self._stop_ffplay()
        self._ensure_ffplay_process()
        logging.info("Switching ffplay input to camera.")
        self.source_process = subprocess.Popen(
            self._camera_command(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.source_started_at = time.monotonic()
        self.current_mode = "camera"

    def update_capture(self, capture: dict[str, int]) -> None:
        old_fps = self.fps
        super().update_capture(capture)
        if self.direct_video_playback:
            return
        self._stop_source_process()
        if self.fps != old_fps:
            self._stop_processes()
        self.source_restart_count = 0
        self.current_mode = None

    def update_curve(self, _curve: dict[str, int]) -> None:
        if self.direct_video_playback:
            return
        self._stop_source_process()
        self.source_restart_count = 0
        self.current_mode = None

    def _read_source_error(self) -> str:
        if self.source_process is None or self.source_process.stderr is None:
            return ""
        try:
            return self.source_process.stderr.read().decode("utf-8", errors="replace").strip()
        except OSError:
            return ""

    def _revert_failed_capture(self) -> None:
        if (
            self.width == self.last_good_capture["width"]
            and self.height == self.last_good_capture["height"]
            and self.fps == self.last_good_capture["fps"]
        ):
            return

        logging.warning(
            "Reverting to last working camera mode: %sx%s @ %sfps.",
            self.last_good_capture["width"],
            self.last_good_capture["height"],
            self.last_good_capture["fps"],
        )
        self.width = self.last_good_capture["width"]
        self.height = self.last_good_capture["height"]
        self.fps = self.last_good_capture["fps"]
        self.state.update_capture(self.last_good_capture)

    def _ensure_ffplay_process(self) -> None:
        if self.ffplay_process is not None and self.ffplay_process.poll() is None:
            return

        logging.info("Starting persistent ffplay display.")
        self.ffplay_process = subprocess.Popen(
            self._ffplay_command(),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _stop_source_process(self) -> None:
        if self.source_process is not None and self.source_process.poll() is None:
            self.source_process.terminate()
            try:
                self.source_process.wait(timeout=0.3)
            except subprocess.TimeoutExpired:
                self.source_process.kill()
                self.source_process.wait(timeout=1)
        self.source_process = None

    def _stop_ffplay(self) -> None:
        if self.ffplay_process is not None and self.ffplay_process.poll() is None:
            if self.ffplay_process.stdin is not None:
                try:
                    self.ffplay_process.stdin.close()
                except OSError:
                    pass
            self.ffplay_process.terminate()
            try:
                self.ffplay_process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.ffplay_process.kill()
                self.ffplay_process.wait(timeout=2)
        self.ffplay_process = None

    def _stop_processes(self) -> None:
        self._stop_source_process()
        self._stop_ffplay()
        self.direct_video_playback = False

    def _publish_frame(self, frame: bytes) -> None:
        with self.frame_condition:
            self.latest_frame = frame
            self.frame_condition.notify_all()

    def _write_to_ffplay(self, frame: bytes) -> None:
        if self.ffplay_process is None or self.ffplay_process.stdin is None:
            return
        if self.ffplay_process.poll() is not None:
            self.ffplay_process = None
            self.current_mode = None
            return
        try:
            self.ffplay_process.stdin.write(frame)
            self.ffplay_process.stdin.flush()
        except BrokenPipeError:
            logging.warning("ffplay pipe closed; restarting display.")
            self.ffplay_process = None
            self.current_mode = None

    def frame_loop(self) -> None:
        logging.info("Using combined ffplay + web preview backend.")
        buffer = b""
        try:
            while self.state.snapshot()["running"]:
                desired_mode = "video" if self.state.snapshot()["show_video"] else "camera"
                if desired_mode != self.current_mode:
                    self._start_mode(desired_mode)
                    buffer = b""

                if self.direct_video_playback:
                    if self.ffplay_process is not None and self.ffplay_process.poll() is not None:
                        logging.warning("ffplay video exited; restarting video playback.")
                        self.current_mode = None
                    time.sleep(0.1)
                    continue

                if self.source_process is None or self.source_process.stdout is None:
                    time.sleep(0.05)
                    continue

                if self.source_process.poll() is not None:
                    source_lifetime = time.monotonic() - self.source_started_at
                    source_error = self._read_source_error()
                    if source_error:
                        logging.warning("ffmpeg source exited: %s", source_error)
                    else:
                        logging.warning("ffmpeg source exited; restarting %s mode.", desired_mode)

                    if desired_mode == "camera" and source_lifetime < 1.0:
                        self.source_restart_count += 1
                    else:
                        self.source_restart_count = 0

                    if self.source_restart_count >= 3:
                        self._revert_failed_capture()
                        self.source_restart_count = 0
                        time.sleep(0.5)
                    else:
                        time.sleep(0.15)

                    self.current_mode = None
                    continue

                chunk = self.source_process.stdout.read(65536)
                if not chunk:
                    time.sleep(0.02)
                    continue

                buffer += chunk
                while True:
                    start = buffer.find(b"\xff\xd8")
                    end = buffer.find(b"\xff\xd9", start + 2)
                    if start == -1 or end == -1:
                        if start > 0:
                            buffer = buffer[start:]
                        break

                    frame = buffer[start : end + 2]
                    buffer = buffer[end + 2 :]

                    requested_mode = "video" if self.state.snapshot()["show_video"] else "camera"
                    if requested_mode != self.current_mode:
                        buffer = b""
                        break

                    self._write_to_ffplay(frame)
                    self._publish_frame(frame)
                    self.last_good_capture = {
                        "width": self.width,
                        "height": self.height,
                        "fps": self.fps,
                    }
                    self.source_restart_count = 0
        finally:
            self.release()

    def mjpeg_stream(self):
        last_sent = 0.0
        while self.state.snapshot()["running"]:
            with self.frame_condition:
                self.frame_condition.wait(timeout=1.0)
                frame = self.latest_frame
            if frame is None:
                continue

            now = time.monotonic()
            delay = self.web_interval - (now - last_sent)
            if delay > 0:
                time.sleep(delay)
            last_sent = time.monotonic()

            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n"
                + f"Content-Length: {len(frame)}\r\n\r\n".encode("ascii")
                + frame
                + b"\r\n"
            )

    def release(self) -> None:
        self._stop_processes()


class CameraSwitcher:
    def __init__(
        self,
        state: SharedState,
        camera_index: int,
        videos_dir: Path,
        width: int,
        height: int,
        fps: int,
        fourcc: str,
        software_controls: bool,
        fullscreen: bool,
    ) -> None:
        self.state = state
        self.camera_index = camera_index
        self.videos_dir = videos_dir
        self.software_controls = software_controls
        self.fullscreen = fullscreen
        self.camera = cv2.VideoCapture(camera_index, cv2.CAP_V4L2)
        if not self.camera.isOpened():
            logging.warning("Camera %s did not open; showing a placeholder frame.", camera_index)

        if self.camera.isOpened():
            self.camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            if fourcc:
                self.camera.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc[:4]))
            self.camera.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            self.camera.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            self.camera.set(cv2.CAP_PROP_FPS, fps)
            logging.info(
                "Camera %s requested %sx%s @ %sfps %s; actual %sx%s @ %.2ffps.",
                camera_index,
                width,
                height,
                fps,
                fourcc,
                int(self.camera.get(cv2.CAP_PROP_FRAME_WIDTH)),
                int(self.camera.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                self.camera.get(cv2.CAP_PROP_FPS),
            )

        self.video_path = find_first_video(videos_dir)
        self.video = self._open_video(self.video_path)
        self.apply_camera_controls()

    def _open_video(self, path: Optional[Path]) -> Optional[cv2.VideoCapture]:
        if path is None:
            logging.warning("No video found in %s.", self.videos_dir)
            return None

        capture = cv2.VideoCapture(str(path))
        if not capture.isOpened():
            logging.warning("Could not open video: %s", path)
            return None

        logging.info("Using alternate video: %s", path)
        return capture

    def apply_camera_controls(self) -> None:
        controls = self.state.snapshot()["controls"]
        if not isinstance(controls, dict):
            return

        if apply_v4l2_controls(self.camera_index, controls):
            return

        if self.camera.isOpened():
            self.camera.set(cv2.CAP_PROP_BRIGHTNESS, float(controls["brightness"]))
            self.camera.set(cv2.CAP_PROP_CONTRAST, float(controls["contrast"]))
            self.camera.set(cv2.CAP_PROP_SATURATION, float(controls["saturation"]))
            self.camera.set(cv2.CAP_PROP_AUTO_EXPOSURE, 1)
            self.camera.set(cv2.CAP_PROP_EXPOSURE, float(controls["exposure"]))

    def update_capture(self, capture: dict[str, int]) -> None:
        self.camera.release()
        self.camera = cv2.VideoCapture(self.camera_index, cv2.CAP_V4L2)
        if self.camera.isOpened():
            self.camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            self.camera.set(cv2.CAP_PROP_FRAME_WIDTH, int(capture["width"]))
            self.camera.set(cv2.CAP_PROP_FRAME_HEIGHT, int(capture["height"]))
            self.camera.set(cv2.CAP_PROP_FPS, int(capture["fps"]))
            self.apply_camera_controls()

    def read_camera_frame(self) -> np.ndarray:
        if self.camera.isOpened():
            ok, frame = self.camera.read()
            if ok:
                return self._apply_software_controls(frame)

        return np.zeros((720, 1280, 3), dtype=np.uint8)

    def read_video_frame(self) -> np.ndarray:
        if self.video is None:
            return self.read_camera_frame()

        ok, frame = self.video.read()
        if ok:
            return frame

        self.video.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ok, frame = self.video.read()
        return frame if ok else self.read_camera_frame()

    def _apply_software_controls(self, frame: np.ndarray) -> np.ndarray:
        if not self.software_controls:
            return frame

        controls = self.state.snapshot()["controls"]
        if not isinstance(controls, dict):
            return frame

        contrast = 1.0 + (float(controls["contrast"]) / 48.0)
        brightness = float(controls["brightness"])
        saturation = float(controls["saturation"]) / DEFAULT_CONTROLS["saturation"]
        if (
            float(controls["contrast"]) == DEFAULT_CONTROLS["contrast"]
            and brightness == DEFAULT_CONTROLS["brightness"]
            and float(controls["saturation"]) == DEFAULT_CONTROLS["saturation"]
        ):
            return frame

        adjusted = cv2.convertScaleAbs(frame, alpha=contrast, beta=brightness)
        if saturation == 1.0:
            return adjusted

        hsv = cv2.cvtColor(adjusted, cv2.COLOR_BGR2HSV).astype(np.float32)
        hsv[:, :, 1] = np.clip(hsv[:, :, 1] * saturation, 0, 255)
        return cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)

    def frame_loop(self) -> None:
        window_name = "Pi Camera Switcher"
        cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
        if self.fullscreen:
            cv2.setWindowProperty(window_name, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)

        logging.info("Press 'v' to toggle video/camera. Press 'q' to quit.")
        while self.state.snapshot()["running"]:
            show_video = bool(self.state.snapshot()["show_video"])
            frame = self.read_video_frame() if show_video else self.read_camera_frame()

            cv2.imshow(window_name, frame)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                self.state.stop()
                break
            if key == ord("v"):
                self.state.toggle_video()

        self.release()

    def release(self) -> None:
        self.camera.release()
        if self.video is not None:
            self.video.release()
        cv2.destroyAllWindows()


def start_gpio_watcher(state: SharedState, pin: int, pull_up: bool) -> Optional[threading.Thread]:
    try:
        from gpiozero import Button
    except ImportError:
        logging.warning("gpiozero is not installed; GPIO switch disabled.")
        return None

    button = Button(pin, pull_up=pull_up, bounce_time=0.05)

    def watch() -> None:
        last_state = button.is_pressed
        state.set_video(last_state)
        while state.snapshot()["running"]:
            current_state = button.is_pressed
            if current_state != last_state:
                state.set_video(current_state)
                last_state = current_state
            time.sleep(0.03)

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    logging.info("GPIO switch enabled on pin %s.", pin)
    return thread


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Camera feed switcher with live web controls.")
    parser.add_argument("--camera-index", type=int, default=0, help="OpenCV camera index.")
    parser.add_argument("--videos-dir", type=Path, default=Path("videos"), help="Folder containing alternate videos.")
    parser.add_argument("--host", default="0.0.0.0", help="Web server bind address.")
    parser.add_argument("--port", type=int, default=8080, help="Web server port.")
    parser.add_argument("--settings-file", type=Path, default=DEFAULT_SETTINGS_FILE, help="JSON file for saved controls.")
    parser.add_argument("--gpio-pin", type=int, help="BCM GPIO pin for physical switch on Raspberry Pi.")
    parser.add_argument("--gpio-pull-up", action="store_true", help="Use an internal pull-up for the GPIO switch.")
    parser.add_argument("--width", type=int, default=3840, help="Requested camera width.")
    parser.add_argument("--height", type=int, default=2160, help="Requested camera height.")
    parser.add_argument("--fps", type=int, default=30, help="Requested camera frames per second.")
    parser.add_argument("--fourcc", default="MJPG", help="Requested V4L2 camera pixel format, e.g. MJPG or YUYV.")
    parser.add_argument(
        "--display-backend",
        choices=("ffplay", "opencv", "web", "both"),
        default="ffplay",
        help="Use ffplay, web, both, or opencv for Python frame processing.",
    )
    parser.add_argument(
        "--web-fps",
        type=int,
        default=10,
        help="Browser preview FPS when using --display-backend both.",
    )
    parser.add_argument(
        "--software-controls",
        action="store_true",
        help="Apply brightness/contrast/saturation in software. Slower at 4K.",
    )
    parser.add_argument("--windowed", action="store_true", help="Do not use fullscreen display.")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)s: %(message)s",
    )

    os.environ.setdefault("OPENCV_VIDEOIO_PRIORITY_MSMF", "0")
    saved_controls, saved_capture, saved_curve = load_saved_settings(args.settings_file)
    capture = {
        "width": args.width,
        "height": args.height,
        "fps": args.fps,
    }
    if args.settings_file.exists():
        capture.update(saved_capture)
    state = SharedState(
        controls=saved_controls,
        capture=capture,
        curve=saved_curve,
        settings_file=args.settings_file,
    )
    if args.display_backend == "ffplay":
        display = FFplaySwitcher(
            state=state,
            camera_index=args.camera_index,
            videos_dir=args.videos_dir,
            width=capture["width"],
            height=capture["height"],
            fps=capture["fps"],
            fullscreen=not args.windowed,
        )
    elif args.display_backend == "web":
        display = WebStreamSwitcher(
            state=state,
            camera_index=args.camera_index,
            videos_dir=args.videos_dir,
            width=capture["width"],
            height=capture["height"],
            fps=capture["fps"],
        )
    elif args.display_backend == "both":
        display = FFplayWebSwitcher(
            state=state,
            camera_index=args.camera_index,
            videos_dir=args.videos_dir,
            width=capture["width"],
            height=capture["height"],
            fps=capture["fps"],
            fullscreen=not args.windowed,
            web_fps=args.web_fps,
        )
    else:
        display = CameraSwitcher(
            state=state,
            camera_index=args.camera_index,
            videos_dir=args.videos_dir,
            width=capture["width"],
            height=capture["height"],
            fps=capture["fps"],
            fourcc=args.fourcc,
            software_controls=args.software_controls,
            fullscreen=not args.windowed,
        )

    if args.gpio_pin is not None:
        start_gpio_watcher(state, args.gpio_pin, args.gpio_pull_up)

    def stop(_signum, _frame) -> None:
        state.stop()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    app = build_app(state, display)
    server = threading.Thread(
        target=lambda: app.run(host=args.host, port=args.port, debug=False, use_reloader=False),
        daemon=True,
    )
    server.start()
    logging.info("Control webpage available at http://%s:%s", args.host, args.port)

    display.frame_loop()


if __name__ == "__main__":
    main()
