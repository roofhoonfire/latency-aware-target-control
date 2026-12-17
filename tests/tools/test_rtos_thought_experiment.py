import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "thought", Path(__file__).resolve().parents[2] / "tools/rtos_thought_experiment.py")
model = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model)


class ThoughtModelTests(unittest.TestCase):
    def test_no_interference_response_equals_cpu_cost(self):
        r = model.simulate(control_cpu_us=4000, baud=0, initial_backlog=0,
                           uart_isr_us=0, tick_isr_us=0)
        self.assertEqual(r['model_max_response_us'], 4000)
        self.assertEqual(r['completed_jobs'], 10)
        self.assertEqual(r['model_deadline_misses'], 0)

    def test_equal_priority_gives_receive_first_tick(self):
        r = model.simulate(priority='equal', control_cpu_us=100, baud=0,
                           initial_backlog=64, rx_byte_cpu_us=100,
                           uart_isr_us=0, tick_isr_us=0, duration_us=20000)
        self.assertEqual(r['model_max_start_delay_us'], 1000)
        self.assertEqual(r['model_max_response_us'], 1100)

    def test_wire_arrival_count_and_overflow(self):
        r = model.simulate(control_cpu_us=19000, rx_byte_cpu_us=100000,
                           initial_backlog=0, duration_us=10000,
                           uart_isr_us=0, tick_isr_us=0)
        self.assertEqual(r['model_byte_arrivals'], 115)
        self.assertEqual(r['model_byte_drops'], 0)
        r = model.simulate(control_cpu_us=19000, initial_backlog=64,
                           duration_us=10000, uart_isr_us=0, tick_isr_us=0)
        self.assertEqual(r['model_byte_drops'], 51)

    def test_overrun_skips_expired_release(self):
        r = model.simulate(control_cpu_us=25000, baud=0, initial_backlog=0,
                           tick_isr_us=0, duration_us=80000)
        self.assertEqual(r['completed_jobs'], 2)
        self.assertEqual(r['model_deadline_misses'], 2)
        self.assertEqual(r['model_skipped_releases'], 2)


if __name__ == '__main__':
    unittest.main()
