"""Regenerate notebook figures from repository evidence.

Created with OpenAI Codex assistance on 2026-12-06 for retrospective
documentation. Reads saved measurements; does not operate hardware or infer
missing samples. Run from the repository root with the vision environment.
"""
from pathlib import Path
import csv
import json
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent

rows = list(csv.DictReader((ROOT / "vision/measurements/mpstesting.csv").open()))
fig, axes = plt.subplots(2, 1, figsize=(9, 6), constrained_layout=True)
t = [float(r["elapsed_s"]) for r in rows]
for key, label in [("inference_ms", "Inference"), ("capture_ms", "Capture"),
                   ("display_ms", "Display"), ("loop_ms", "Complete loop")]:
    axes[0].plot(t, [float(r[key]) for r in rows], label=label, linewidth=1)
axes[0].set(yscale="log", xlabel="Recorded elapsed time (s)", ylabel="Duration (ms)",
            title="Saved MPS run: all 268 rows, including startup")
axes[0].legend(ncol=2)
for key, label in [("pan_error_deg", "Pan"), ("tilt_error_deg", "Tilt")]:
    axes[1].plot(t, [float(r[key]) for r in rows], label=label, linewidth=1)
axes[1].set(xlabel="Recorded elapsed time (s)", ylabel="Camera angular error (deg)",
            title="Image-derived errors; no external pointing ground truth")
axes[1].legend()
for ax in axes:
    ax.grid(alpha=.25)
fig.savefig(OUT / "mps_measurements.png", dpi=160)
plt.close(fig)

data = json.loads((ROOT / "vision/benchmarks/apple-m3pro-final-20261028.json").read_text())
selected = [r for r in data["results"] if "yolo26s" in r["model"] and r["imgsz"] == 640]
fig, ax = plt.subplots(figsize=(8, 4), constrained_layout=True)
bars = ax.bar([r["backend"] for r in selected], [r["mean_ms"] for r in selected])
ax.bar_label(bars, fmt="%.3f")
ax.set(xlabel="YOLO26s inference backend (640 input setting)",
       ylabel="Mean inference duration (ms)", ylim=(0, 13),
       title="Saved 2026-10-28 benchmark: 20 warmups, 300 iterations")
ax.grid(axis="y", alpha=.25)
fig.savefig(OUT / "backend_comparison.png", dpi=160)
plt.close(fig)

# These six points are transcribed from the dated bench note, not new trials.
accel = [75, 86.25, 99.187, 114.066, 131.175, 150]
arrival = [275, 262, 244, 240, 238, 200]
fig, ax = plt.subplots(figsize=(8, 4), constrained_layout=True)
ax.plot(accel, arrival, "o-")
ax.set(xlabel="Configured acceleration (RPM/s)", ylabel="Worst ±1° arrival time (ms)",
       title="2026-10-27 local ±5° trials: published bench-note results")
ax.grid(alpha=.25)
fig.savefig(OUT / "acceleration_search.png", dpi=160)
plt.close(fig)
