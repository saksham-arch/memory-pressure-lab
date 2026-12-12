from dataclasses import dataclass
from math import isfinite
import mmap
import platform
import resource
from statistics import median
from time import perf_counter_ns, sleep
from typing import Callable, Iterable, Optional

MIB = 1024 * 1024
MAX_TOTAL_MIB = 512


@dataclass(frozen=True)
class Observation:
    step_bytes: int
    step_elapsed_ns: int
    allocated_bytes: int
    elapsed_ns: int
    baseline_peak_rss_bytes: int
    peak_rss_bytes: int
    peak_rss_step_delta_bytes: int
    peak_rss_delta_bytes: int
    touch_pages: bool = False


@dataclass(frozen=True)
class ProbeSummary:
    step_count: int
    allocated_bytes: int
    elapsed_ns: int
    baseline_peak_rss_bytes: int
    maximum_peak_rss_bytes: int
    peak_rss_delta_bytes: int
    peak_rss_growth_ratio: float
    largest_step_peak_rss_delta_bytes: int
    median_step_peak_rss_delta_bytes: float
    median_advancing_step_peak_rss_delta_bytes: Optional[float]
    steps_with_peak_rss_growth: int
    median_step_elapsed_ns: float
    maximum_step_elapsed_ns: int
    touch_pages: bool


def allocation_plan(total_mib: int, step_mib: int) -> list[int]:
    if total_mib < 1 or total_mib > MAX_TOTAL_MIB:
        raise ValueError(f"total_mib must be between 1 and {MAX_TOTAL_MIB}")
    if step_mib < 1 or step_mib > total_mib:
        raise ValueError("step_mib must be between 1 and total_mib")
    plan: list[int] = []
    remaining = total_mib
    while remaining:
        next_step = min(step_mib, remaining)
        plan.append(next_step * MIB)
        remaining -= next_step
    return plan


def peak_rss_bytes(raw_value: int, system: str = platform.system()) -> int:
    """Normalize getrusage peak RSS, which is KiB on Linux and bytes on macOS."""
    return raw_value * 1024 if system == "Linux" else raw_value


def read_peak_rss_bytes() -> int:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return peak_rss_bytes(usage.ru_maxrss)


def _touch_pages(block: bytearray) -> None:
    for offset in range(0, len(block), mmap.PAGESIZE):
        block[offset] = 1


def run_probe(
    total_mib: int,
    step_mib: int,
    *,
    pause_seconds: float = 0,
    touch_pages: bool = False,
    clock: Callable[[], int] = perf_counter_ns,
    rss_reader: Callable[[], int] = read_peak_rss_bytes,
) -> list[Observation]:
    if not isfinite(pause_seconds) or pause_seconds < 0:
        raise ValueError("pause_seconds must be finite and non-negative")
    plan = allocation_plan(total_mib, step_mib)
    retained: list[bytearray] = []
    observations: list[Observation] = []
    allocated = 0
    baseline_peak_rss = rss_reader()
    previous_peak_rss = baseline_peak_rss
    started = clock()
    previous = started
    for size in plan:
        block = bytearray(size)
        retained.append(block)
        if touch_pages:
            _touch_pages(block)
        allocated += size
        if pause_seconds:
            sleep(pause_seconds)
        peak_rss = max(previous_peak_rss, rss_reader())
        observed_at = clock()
        if observed_at < previous:
            raise ValueError("clock must be monotonic")
        observations.append(
            Observation(
                size,
                observed_at - previous,
                allocated,
                observed_at - started,
                baseline_peak_rss,
                peak_rss,
                peak_rss - previous_peak_rss,
                peak_rss - baseline_peak_rss,
                touch_pages,
            )
        )
        previous = observed_at
        previous_peak_rss = peak_rss
    return observations


def summarize_observations(observations: Iterable[Observation]) -> ProbeSummary:
    items = list(observations)
    if not items:
        raise ValueError("at least one observation is required")
    baseline = items[0].baseline_peak_rss_bytes
    if baseline < 0:
        raise ValueError("baseline peak RSS must be non-negative")
    if any(item.baseline_peak_rss_bytes != baseline for item in items):
        raise ValueError("observations must share one baseline")
    if any(item.touch_pages != items[0].touch_pages for item in items):
        raise ValueError("observations must share one page-touch setting")
    allocated = 0
    elapsed = 0
    previous_peak_rss = baseline
    for item in items:
        if item.step_bytes <= 0 or item.step_elapsed_ns < 0:
            raise ValueError(
                "steps must have positive allocation and non-negative time"
            )
        allocated += item.step_bytes
        elapsed += item.step_elapsed_ns
        if item.allocated_bytes != allocated or item.elapsed_ns != elapsed:
            raise ValueError("cumulative allocation and time must match step totals")
        if (
            item.peak_rss_bytes < previous_peak_rss
            or item.peak_rss_step_delta_bytes
            != item.peak_rss_bytes - previous_peak_rss
            or item.peak_rss_delta_bytes != item.peak_rss_bytes - baseline
        ):
            raise ValueError("peak RSS and growth deltas must match the high-water mark")
        previous_peak_rss = item.peak_rss_bytes
    advancing_step_deltas = [
        item.peak_rss_step_delta_bytes
        for item in items
        if item.peak_rss_step_delta_bytes > 0
    ]
    return ProbeSummary(
        step_count=len(items),
        allocated_bytes=items[-1].allocated_bytes,
        elapsed_ns=items[-1].elapsed_ns,
        baseline_peak_rss_bytes=baseline,
        maximum_peak_rss_bytes=max(item.peak_rss_bytes for item in items),
        peak_rss_delta_bytes=max(item.peak_rss_delta_bytes for item in items),
        peak_rss_growth_ratio=(
            max(item.peak_rss_delta_bytes for item in items)
            / items[-1].allocated_bytes
        ),
        largest_step_peak_rss_delta_bytes=max(
            item.peak_rss_step_delta_bytes for item in items
        ),
        median_step_peak_rss_delta_bytes=median(
            item.peak_rss_step_delta_bytes for item in items
        ),
        median_advancing_step_peak_rss_delta_bytes=(
            median(advancing_step_deltas) if advancing_step_deltas else None
        ),
        steps_with_peak_rss_growth=len(advancing_step_deltas),
        median_step_elapsed_ns=median(item.step_elapsed_ns for item in items),
        maximum_step_elapsed_ns=max(item.step_elapsed_ns for item in items),
        touch_pages=items[0].touch_pages,
    )
