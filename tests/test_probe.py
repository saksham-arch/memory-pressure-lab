import mmap
import unittest

from memory_pressure_lab.probe import (
    MIB,
    Observation,
    _touch_pages,
    allocation_plan,
    peak_rss_bytes,
    run_probe,
    summarize_observations,
)


class ProbeTests(unittest.TestCase):
    def test_page_touching_covers_each_allocated_page(self) -> None:
        block = bytearray(2 * mmap.PAGESIZE + 1)
        _touch_pages(block)
        self.assertEqual(
            [block[0], block[mmap.PAGESIZE], block[2 * mmap.PAGESIZE]],
            [1, 1, 1],
        )
        self.assertEqual(block[1], 0)

    def test_probe_records_page_touch_setting(self) -> None:
        result = run_probe(
            1,
            1,
            touch_pages=True,
            clock=iter([0, 1]).__next__,
            rss_reader=lambda: 100,
        )
        self.assertTrue(result[0].touch_pages)
        self.assertTrue(summarize_observations(result).touch_pages)

    def test_summary_rejects_mixed_page_touch_settings(self) -> None:
        observations = [
            Observation(MIB, 1, MIB, 1, 100, 110, 10, 10, False),
            Observation(MIB, 1, 2 * MIB, 2, 100, 120, 10, 20, True),
        ]
        with self.assertRaisesRegex(ValueError, "page-touch setting"):
            summarize_observations(observations)

    def test_plan_includes_partial_final_step(self) -> None:
        self.assertEqual(allocation_plan(10, 4), [4 * MIB, 4 * MIB, 2 * MIB])

    def test_rejects_unsafe_or_invalid_plans(self) -> None:
        for total, step in ((0, 1), (513, 1), (8, 0), (8, 9)):
            with self.subTest(total=total, step=step), self.assertRaises(ValueError):
                allocation_plan(total, step)

    def test_invalid_plan_does_not_sample_resources(self) -> None:
        def unexpected_sample() -> int:
            self.fail("invalid configuration must be rejected before sampling")

        with self.assertRaises(ValueError):
            run_probe(513, 1, clock=unexpected_sample, rss_reader=unexpected_sample)

    def test_normalizes_linux_peak_rss(self) -> None:
        self.assertEqual(peak_rss_bytes(2, "Linux"), 2048)
        self.assertEqual(peak_rss_bytes(2, "Darwin"), 2)

    def test_small_probe_reports_each_step(self) -> None:
        ticks = iter([0, 10, 20])
        rss_values = iter([100, 120, 150])
        results = run_probe(
            2,
            1,
            clock=lambda: next(ticks),
            rss_reader=lambda: next(rss_values),
        )
        self.assertEqual([item.step_bytes for item in results], [MIB, MIB])
        self.assertEqual([item.step_elapsed_ns for item in results], [10, 10])
        self.assertEqual([item.allocated_bytes for item in results], [MIB, 2 * MIB])
        self.assertEqual([item.elapsed_ns for item in results], [10, 20])
        self.assertEqual([item.baseline_peak_rss_bytes for item in results], [100, 100])
        self.assertEqual([item.peak_rss_step_delta_bytes for item in results], [20, 30])
        self.assertEqual([item.peak_rss_delta_bytes for item in results], [20, 50])

    def test_rejects_non_monotonic_clock(self) -> None:
        ticks = iter([10, 5])
        with self.assertRaises(ValueError):
            run_probe(1, 1, clock=lambda: next(ticks), rss_reader=lambda: 100)

    def test_rejects_non_finite_pause_before_allocation(self) -> None:
        for pause in (-1, float("nan"), float("inf")):
            with self.subTest(pause=pause), self.assertRaises(ValueError):
                run_probe(1, 1, pause_seconds=pause)

    def test_peak_rss_delta_never_goes_negative(self) -> None:
        rss_values = iter([100, 90])
        result = run_probe(
            1,
            1,
            clock=iter([0, 1]).__next__,
            rss_reader=lambda: next(rss_values),
        )
        self.assertEqual(result[0].baseline_peak_rss_bytes, 100)
        self.assertEqual(result[0].peak_rss_step_delta_bytes, 0)
        self.assertEqual(result[0].peak_rss_delta_bytes, 0)

    def test_step_delta_does_not_recount_after_peak_reader_decreases(self) -> None:
        rss_values = iter([100, 150, 140, 180])
        results = run_probe(
            3,
            1,
            clock=iter([0, 1, 2, 3]).__next__,
            rss_reader=lambda: next(rss_values),
        )
        self.assertEqual(
            [item.peak_rss_step_delta_bytes for item in results],
            [50, 0, 30],
        )
        self.assertEqual([item.peak_rss_bytes for item in results], [150, 150, 180])
        self.assertEqual(
            [item.peak_rss_delta_bytes for item in results],
            [50, 50, 80],
        )

    def test_summarizes_probe_high_water_observations(self) -> None:
        observations = [
            Observation(MIB, 10, MIB, 10, 100, 120, 20, 20),
            Observation(MIB, 15, 2 * MIB, 25, 100, 150, 30, 50),
        ]

        summary = summarize_observations(observations)

        self.assertEqual(summary.step_count, 2)
        self.assertEqual(summary.allocated_bytes, 2 * MIB)
        self.assertEqual(summary.elapsed_ns, 25)
        self.assertEqual(summary.baseline_peak_rss_bytes, 100)
        self.assertEqual(summary.maximum_peak_rss_bytes, 150)
        self.assertEqual(summary.peak_rss_delta_bytes, 50)
        self.assertEqual(summary.peak_rss_growth_ratio, 50 / (2 * MIB))
        self.assertEqual(summary.largest_step_peak_rss_delta_bytes, 30)
        self.assertEqual(summary.median_step_peak_rss_delta_bytes, 25)
        self.assertEqual(summary.median_advancing_step_peak_rss_delta_bytes, 25)
        self.assertEqual(summary.steps_with_peak_rss_growth, 2)
        self.assertEqual(summary.median_step_elapsed_ns, 12.5)
        self.assertEqual(summary.maximum_step_elapsed_ns, 15)

    def test_summary_step_timing_retains_an_outlier(self) -> None:
        observations = [
            Observation(MIB, 10, MIB, 10, 100, 120, 20, 20),
            Observation(MIB, 100, 2 * MIB, 110, 100, 150, 30, 50),
            Observation(MIB, 20, 3 * MIB, 130, 100, 160, 10, 60),
        ]

        summary = summarize_observations(observations)

        self.assertEqual(summary.median_step_elapsed_ns, 20)
        self.assertEqual(summary.maximum_step_elapsed_ns, 100)

    def test_summary_counts_steps_that_advance_peak_rss(self) -> None:
        observations = [
            Observation(MIB, 10, MIB, 10, 100, 120, 20, 20),
            Observation(MIB, 10, 2 * MIB, 20, 100, 120, 0, 20),
            Observation(MIB, 10, 3 * MIB, 30, 100, 150, 30, 50),
        ]

        summary = summarize_observations(observations)

        self.assertEqual(summary.median_step_peak_rss_delta_bytes, 20)
        self.assertEqual(summary.median_advancing_step_peak_rss_delta_bytes, 25)
        self.assertEqual(summary.steps_with_peak_rss_growth, 2)

    def test_summary_has_no_advancing_median_when_peak_never_grows(self) -> None:
        summary = summarize_observations(
            [
                Observation(MIB, 10, MIB, 10, 100, 100, 0, 0),
                Observation(MIB, 10, 2 * MIB, 20, 100, 100, 0, 0),
            ]
        )

        self.assertIsNone(summary.median_advancing_step_peak_rss_delta_bytes)
        self.assertEqual(summary.steps_with_peak_rss_growth, 0)

    def test_summary_ratio_uses_requested_allocation(self) -> None:
        summary = summarize_observations(
            [Observation(100, 1, 100, 1, 1_000, 1_050, 50, 50)]
        )

        self.assertEqual(summary.peak_rss_growth_ratio, 0.5)

    def test_rejects_empty_or_mixed_baseline_summary(self) -> None:
        with self.assertRaises(ValueError):
            summarize_observations([])
        with self.assertRaises(ValueError):
            summarize_observations(
                [
                    Observation(MIB, 1, MIB, 1, 100, 110, 10, 10),
                    Observation(MIB, 1, 2 * MIB, 2, 200, 220, 10, 20),
                ]
            )
        with self.assertRaises(ValueError):
            summarize_observations(
                [
                    Observation(MIB, 1, 2 * MIB, 2, 100, 120, 20, 20),
                    Observation(MIB, 1, MIB, 1, 100, 120, 0, 20),
                ]
            )
        with self.assertRaises(ValueError):
            summarize_observations(
                [Observation(MIB, 1, 0, 1, 100, 120, 20, 20)]
            )

    def test_rejects_cumulative_totals_inconsistent_with_steps(self) -> None:
        valid_first = Observation(MIB, 10, MIB, 10, 100, 120, 20, 20)
        invalid_followups = (
            Observation(MIB, 5, 3 * MIB, 15, 100, 130, 10, 30),
            Observation(MIB, 5, 2 * MIB, 20, 100, 130, 10, 30),
            Observation(0, 5, MIB, 15, 100, 130, 10, 30),
            Observation(MIB, -1, 2 * MIB, 9, 100, 130, 10, 30),
        )
        for observation in invalid_followups:
            with self.subTest(observation=observation), self.assertRaises(ValueError):
                summarize_observations([valid_first, observation])

    def test_rejects_inconsistent_peak_rss_accounting(self) -> None:
        first = Observation(MIB, 10, MIB, 10, 100, 120, 20, 20)
        invalid_followups = (
            Observation(MIB, 10, 2 * MIB, 20, 100, 115, 0, 15),
            Observation(MIB, 10, 2 * MIB, 20, 100, 130, 5, 30),
            Observation(MIB, 10, 2 * MIB, 20, 100, 130, 10, 35),
        )
        for observation in invalid_followups:
            with self.subTest(observation=observation), self.assertRaisesRegex(
                ValueError, "peak RSS and growth deltas"
            ):
                summarize_observations([first, observation])

        with self.assertRaisesRegex(ValueError, "baseline peak RSS"):
            summarize_observations(
                [Observation(MIB, 1, MIB, 1, -1, 0, 1, 1)]
            )


if __name__ == "__main__":
    unittest.main()
