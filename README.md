# memory-pressure-lab

A bounded, explicit memory-pressure probe for observing how a process behaves
as resident memory grows. The default command is a dry run; allocation starts
only when `--run` is supplied.

Pause durations must be finite and non-negative; invalid values are rejected
before the probe allocates memory.
The allocation plan is also validated before reading RSS or starting the clock.

```bash
PYTHONPATH=src python3 -m memory_pressure_lab --total-mib 64 --step-mib 8
PYTHONPATH=src python3 -m memory_pressure_lab --total-mib 64 --step-mib 8 --run
PYTHONPATH=src python3 -m memory_pressure_lab --total-mib 64 --step-mib 8 --touch-pages --run
PYTHONPATH=src python3 -m memory_pressure_lab --total-mib 64 --step-mib 8 --run --summary
PYTHONPATH=src python3 -m unittest discover -s tests
```

The probe caps requested allocation at 512 MiB and reports per-step elapsed time
(including any requested pause), cumulative elapsed time, and observed peak
RSS. Peak RSS is a process high-water mark, not current live memory, and
operating systems may account for resident pages differently.
`--touch-pages` writes one byte in each allocated page before sampling RSS.
This can make lazy page commitment more visible, but the writes are part of the
timed workload and the high-water RSS still depends on the operating system.
The setting is recorded in observations and summaries; compare runs only when
their page-touch settings match. Dry-run output includes the planned setting.

Each observation also reports peak-RSS growth relative to the process baseline
captured immediately before the probe. Since peak RSS is monotonic on supported
platforms, that delta describes high-water growth rather than retained live
memory. The baseline value is retained in every observation, and per-step
growth reports only a new increase beyond the greatest peak seen by earlier
steps. A zero step delta means the recorded high-water mark did not advance; it
does not prove that the allocation had no memory cost.

If a sampler reports a lower value later, the probe retains the highest value
already observed so cumulative growth does not move backward.

`--summary` retains every observation and adds step count, requested allocation,
elapsed time, median and maximum step elapsed time, the largest per-step peak
increase, and total peak-RSS growth from the shared baseline. Step timing covers
the entire probe step, including any requested pause, RSS sampling, and clock
overhead; it is useful for spotting outlier steps but is not allocator-only
latency. The summary also reports `peak_rss_growth_ratio`, which divides growth
by requested allocation. The ratio can be below or above 1 because of allocator
behavior, page accounting, unrelated process activity, and an already-elevated
high-water mark. It is an observation for comparing controlled runs, not an
allocation-efficiency score. These remain high-water-mark observations; the
summary does not estimate current live memory or prove that memory is retained.

Summary input is checked against its per-step allocation and elapsed-time totals;
inconsistent cumulative observations are rejected rather than summarized.
It also checks that peak RSS never decreases and that each step and cumulative
growth delta matches the reported high-water mark. This catches inconsistent
externally supplied observations; it does not establish why RSS changed.

The summary also reports the median per-step peak-RSS increase, the median among
only steps that advanced the peak, and the number of advancing steps. The
advancing-only median is `null` when no step records growth. Together with the
largest increase, these distinguish typical positive jumps from plateaus. The
advancing-only statistic deliberately excludes zero-delta steps, so it must be
read alongside the advancing-step count; it is not representative of every
allocation step. A plateau can reflect page reuse or high-water-mark behavior
and is not proof that a step had no memory cost.
