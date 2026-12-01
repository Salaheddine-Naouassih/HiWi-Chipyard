#!/usr/bin/env python3
"""
plot_boom.py - plots for the BOOM optical-flow runs (one log file per frame pair).

Run it with:
    python3 plot_boom.py

It reads every optflow_pair_*.log in BOOM_DIR and writes into OUTPUT_DIR:
    boom_1_cycles_vs_instret.png   cycles and instret per pair, each divided by its mean
    boom_2_cycles_vs_count.png     cycles against the number of above-threshold pixels
    boom_3_ipc.png                 instructions per cycle for each pair
    boom_4_dcache_misses.png       D$ misses per pair against a simple streaming estimate
    boom_metrics.csv               the numbers behind the plots
    summary.txt                    mean / min / max of every metric
"""

import csv
import os

import matplotlib
matplotlib.use("Agg")  # draw into files only, no screen needed on the server
import matplotlib.pyplot as plt
import numpy as np


# ---------------------------------------------------------------- settings
BOOM_DIR = "/scratch/naouasal/chipyard/tests/optflow_boom_pair_results"
OUTPUT_DIR = os.path.join(BOOM_DIR, "plots")

# Image size used by the kernel: IMG_WIDTH * IMG_HEIGHT (from optflow_frames.h).
PIXELS = 102240

# Used for the "expected D$ misses" line in plot 4.
# Per pixel the kernel touches: flow_x and flow_y written (4 + 4 bytes),
# the same arrays read again in the second loop (4 + 4 bytes),
# and two 8-bit input frames (1 + 1 bytes).
BYTES_STREAMED_PER_PIXEL = 8 + 8 + 2
LINE_BYTES = 64  # cache line size


# ---------------------------------------------------------------- reading logs
def get_pair_number(file_name):
    # "optflow_pair_02_02_03.log" -> 2
    pieces = file_name.split("_")
    return int(pieces[2])


def read_boom_log(path):
    """Read one log. Returns a dictionary of numbers, or None if the run is incomplete."""
    hpm_values = {}
    plain_numbers = []

    with open(path) as log_file:
        for line in log_file:
            line = line.strip()
            if line.startswith("HPM,"):
                parts = line.split(",")
                if len(parts) == 3:
                    name = parts[1]
                    hpm_values[name] = int(parts[2])
            elif line.isdigit():
                plain_numbers.append(int(line))

    # The program prints three plain numbers first: count, cycles, instret.
    if len(plain_numbers) < 3:
        return None

    for needed in ("cycles", "instret", "dcache_miss", "dcache_release"):
        if needed not in hpm_values:
            return None

    run = {}
    run["count"] = plain_numbers[0]          # pixels above the threshold
    run["cycles"] = hpm_values["cycles"]
    run["instret"] = hpm_values["instret"]
    run["dcache_miss"] = hpm_values["dcache_miss"]
    run["dcache_release"] = hpm_values["dcache_release"]
    run["ipc"] = run["instret"] / run["cycles"]
    return run


def load_runs():
    runs = []
    file_names = sorted(os.listdir(BOOM_DIR))
    for file_name in file_names:
        if not file_name.startswith("optflow_pair_"):
            continue
        if not file_name.endswith(".log"):
            continue

        path = os.path.join(BOOM_DIR, file_name)
        run = read_boom_log(path)
        if run is None:
            print(f"skipping {file_name} (empty or incomplete)")
            continue

        run["pair"] = get_pair_number(file_name)
        runs.append(run)
    return runs


# ---------------------------------------------------------------- small helpers
def get_column(runs, key):
    values = []
    for run in runs:
        values.append(run[key])
    return values


def mean(values):
    return sum(values) / len(values)


def linear_fit(x_values, y_values):
    """Fit y = slope * x + intercept and return slope, intercept and R squared."""
    x = np.array(x_values, dtype=float)
    y = np.array(y_values, dtype=float)

    slope, intercept = np.polyfit(x, y, 1)

    predicted = slope * x + intercept
    error_sum = np.sum((y - predicted) ** 2)
    total_sum = np.sum((y - np.mean(y)) ** 2)
    r_squared = 1.0 - error_sum / total_sum
    return slope, intercept, r_squared


# ---------------------------------------------------------------- plots
def plot_cycles_vs_instret(runs):
    """Both curves are divided by their own mean, so they can share one axis."""
    pairs = get_column(runs, "pair")
    cycles = get_column(runs, "cycles")
    instret = get_column(runs, "instret")

    mean_cycles = mean(cycles)
    mean_instret = mean(instret)

    cycles_relative = []
    instret_relative = []
    for index in range(len(runs)):
        cycles_relative.append(cycles[index] / mean_cycles)
        instret_relative.append(instret[index] / mean_instret)

    plt.figure(figsize=(9, 5))
    plt.plot(pairs, cycles_relative, marker="o", label="cycles / mean")
    plt.plot(pairs, instret_relative, marker="s", label="instructions retired / mean")
    plt.axhline(1.0, color="gray", linestyle="--", linewidth=0.8)
    plt.xlabel("frame pair")
    plt.ylabel("value divided by its mean")
    plt.title("Same work every pair (flat line), but the runtime still changes")
    plt.xticks(pairs)
    plt.grid(alpha=0.3)
    plt.legend()
    plt.tight_layout()
    plt.savefig(os.path.join(OUTPUT_DIR, "boom_1_cycles_vs_instret.png"), dpi=140)
    plt.close()


def plot_cycles_vs_count(runs):
    """Does the runtime depend on how much of the image is above the threshold?"""
    pairs = get_column(runs, "pair")
    counts = get_column(runs, "count")
    cycles = get_column(runs, "cycles")

    slope, intercept, r_squared = linear_fit(counts, cycles)

    line_x = np.linspace(min(counts), max(counts), 50)
    line_y = slope * line_x + intercept

    plt.figure(figsize=(8, 6))
    plt.scatter(counts, cycles)
    for run in runs:
        plt.annotate(str(run["pair"]), (run["count"], run["cycles"]),
                     textcoords="offset points", xytext=(4, 4), fontsize=8)
    plt.plot(line_x, line_y, linestyle="--", color="tab:red")
    plt.xlabel("pixels above threshold (count)")
    plt.ylabel("cycles")
    plt.title(f"Cycles vs image content: {slope:.1f} cycles per extra pixel, R² = {r_squared:.2f}\n"
              "(labels are frame pair numbers)")
    plt.grid(alpha=0.3)
    plt.tight_layout()
    plt.savefig(os.path.join(OUTPUT_DIR, "boom_2_cycles_vs_count.png"), dpi=140)
    plt.close()


def plot_ipc(runs):
    pairs = get_column(runs, "pair")
    ipc_values = get_column(runs, "ipc")
    mean_ipc = mean(ipc_values)

    plt.figure(figsize=(9, 5))
    plt.bar(pairs, ipc_values)
    plt.axhline(mean_ipc, color="black", linestyle="--", linewidth=0.8)
    plt.xlabel("frame pair")
    plt.ylabel("instructions per cycle (IPC)")
    plt.title(f"IPC per pair (mean {mean_ipc:.2f}), far below the core's issue width")
    plt.xticks(pairs)
    plt.grid(alpha=0.3, axis="y")
    plt.tight_layout()
    plt.savefig(os.path.join(OUTPUT_DIR, "boom_3_ipc.png"), dpi=140)
    plt.close()


def plot_dcache_misses(runs):
    pairs = get_column(runs, "pair")
    misses = get_column(runs, "dcache_miss")

    expected_misses = PIXELS * BYTES_STREAMED_PER_PIXEL / LINE_BYTES

    plt.figure(figsize=(9, 5))
    plt.bar(pairs, misses)
    plt.axhline(expected_misses, color="tab:red", linestyle="--",
                label=f"streaming estimate: {expected_misses:.0f}")
    plt.xlabel("frame pair")
    plt.ylabel("D$ misses")
    plt.title("D$ misses per pair against a simple streaming estimate")
    plt.xticks(pairs)
    plt.grid(alpha=0.3, axis="y")
    plt.legend()
    plt.tight_layout()
    plt.savefig(os.path.join(OUTPUT_DIR, "boom_4_dcache_misses.png"), dpi=140)
    plt.close()


# ---------------------------------------------------------------- csv and summary
def write_csv(runs):
    path = os.path.join(OUTPUT_DIR, "boom_metrics.csv")
    with open(path, "w", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(["pair", "count", "cycles", "instret", "ipc",
                         "dcache_miss", "dcache_release"])
        for run in runs:
            writer.writerow([run["pair"], run["count"], run["cycles"], run["instret"],
                             run["ipc"], run["dcache_miss"], run["dcache_release"]])


def write_summary(runs):
    lines = []
    lines.append(f"{len(runs)} pairs read from {BOOM_DIR}")
    lines.append("")
    lines.append(f"{'metric':<16}{'mean':>14}{'min':>14}{'max':>14}")

    for key in ("count", "cycles", "instret", "ipc", "dcache_miss", "dcache_release"):
        values = get_column(runs, key)
        lines.append(f"{key:<16}{mean(values):>14.5g}{min(values):>14.5g}{max(values):>14.5g}")

    text = "\n".join(lines)
    print(text)
    with open(os.path.join(OUTPUT_DIR, "summary.txt"), "w") as summary_file:
        summary_file.write(text + "\n")


# ---------------------------------------------------------------- main
def main():
    runs = load_runs()
    if len(runs) < 3:
        print("Need at least 3 complete logs to plot. Check BOOM_DIR.")
        return

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    plot_cycles_vs_instret(runs)
    plot_cycles_vs_count(runs)
    plot_ipc(runs)
    plot_dcache_misses(runs)
    write_csv(runs)
    write_summary(runs)

    print(f"\nPlots, CSV and summary written to {OUTPUT_DIR}")


main()