"""ASSUMPTION-BASED scheduler/byte-queue model; NOT STM32 execution or measurement.

One-us discrete steps, one CPU, 20-ms control releases, 1-ms time slicing.
UART ISR and tick costs are injected assumptions. No instruction emulation,
UART hardware FIFO, context-switch cost, cache, critical sections, timer daemon,
target-frame queue, or physical PWM. Use for design tradeoffs, not WCET claims.
"""
import argparse
import json
from pathlib import Path


def simulate(*, priority="control", control_cpu_us=4000, rx_byte_cpu_us=30,
             uart_isr_us=2, tick_isr_us=5, initial_backlog=64,
             duration_us=200000, baud=115200, period_us=20000, tick_us=1000):
    if priority not in ("control", "equal", "receive"):
        raise ValueError("Unknown priority policy")
    if min(control_cpu_us, rx_byte_cpu_us, duration_us, period_us, tick_us) <= 0:
        raise ValueError("Positive execution costs, periods and duration required")
    if min(uart_isr_us, tick_isr_us, initial_backlog, baud) < 0 or initial_backlog > 128:
        raise ValueError("Invalid workload")
    queue = initial_backlog
    queue_max, drops, arrivals = queue, 0, 0
    control_left = rx_left = irq_left = 0
    released = started = None
    next_release = 0
    current = "receive"  # equal-priority worst initial choice in this model
    accumulator = 0
    responses, starts = [], []
    skipped = 0
    for now in range(duration_us):
        if control_left == 0 and now >= next_release:
            released, started = next_release, None
            control_left = control_cpu_us
        accumulator += baud
        if accumulator >= 10000000:  # 10 bits/byte * 1e6 microseconds/second
            accumulator -= 10000000
            arrivals += 1
            # Abstract immediate enqueue; pending IRQ service is charged to CPU.
            # Peripheral overrun and per-byte ISR latency are not modeled.
            if queue < 128:
                queue += 1
                queue_max = max(queue_max, queue)
            else:
                drops += 1
            irq_left += uart_isr_us
        if now % tick_us == 0:
            irq_left += tick_isr_us
            if priority == "equal" and now and control_left and (queue or rx_left):
                current = "receive" if current == "control" else "control"
        if irq_left:
            irq_left -= 1
            continue
        control_ready, rx_ready = control_left > 0, bool(queue or rx_left)
        if priority == "control":
            selected = "control" if control_ready else "receive"
        elif priority == "receive":
            selected = "receive" if rx_ready else "control"
        else:
            if current == "control" and not control_ready:
                current = "receive"
            elif current == "receive" and not rx_ready:
                current = "control"
            selected = current
        if selected == "control" and control_ready:
            if started is None:
                started = now
                starts.append(now - released)
            control_left -= 1
            if not control_left:
                completed = now + 1
                responses.append(completed - released)
                steps = max(1, (completed - released) // period_us + 1)
                skipped += steps - 1
                next_release = released + steps * period_us
        elif selected == "receive" and rx_ready:
            if not rx_left:
                queue -= 1
                rx_left = rx_byte_cpu_us
            rx_left -= 1
    unfinished_overdue = int(control_left > 0 and duration_us - released > period_us)
    return dict(priority=priority, control_cpu_us=control_cpu_us,
                rx_byte_cpu_us=rx_byte_cpu_us, uart_isr_us=uart_isr_us,
                tick_isr_us=tick_isr_us, initial_backlog=initial_backlog,
                duration_us=duration_us, baud=baud, period_us=period_us,
                tick_us=tick_us, completed_jobs=len(responses),
                unfinished_jobs=int(control_left > 0),
                model_max_start_delay_us=max(starts, default=None),
                model_max_response_us=max(responses, default=None),
                model_deadline_misses=sum(r > period_us for r in responses) + unfinished_overdue,
                model_skipped_releases=skipped,
                model_byte_queue_max=queue_max, model_byte_drops=drops,
                model_byte_arrivals=arrivals)


def run_sweep(output):
    rows = [simulate(priority=p, control_cpu_us=c)
            for c in (200, 1000, 4000, 6000, 12000)
            for p in ("equal", "control", "receive")]
    result = {
        "evidence_type": "ASSUMPTION_BASED_MODEL_NOT_HARDWARE_MEASUREMENT",
        "source_settings": {"stm32_nominal_cpu_hz": 25000000, "uart_baud": 115200,
                            "bits_per_byte": 10, "byte_queue_capacity": 128,
                            "control_period_us": 20000, "tick_us": 1000},
        "assumptions": {"receive_cpu_us_per_byte": 30, "uart_isr_cpu_us_per_byte": 2,
                        "tick_isr_cpu_us": 5, "initial_queue_backlog": 64,
                        "duration_us": 200000, "context_switch_cost_us": 0,
                        "control_cpu_costs_us": [200, 1000, 4000, 6000, 12000]},
        "rows": rows,
    }
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    (output / "assumed_model.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    lines = ["# ASSUMED MODEL — 보드 실측값 아님", "",
             "수신 30μs/byte, UART ISR 2μs/byte, tick ISR 5μs, 초기 backlog 64를 가정.",
             "115200bps 연속 입력, 200ms 가상 시간. 제어 비용은 가정한 순수 CPU 시간.",
             "문맥전환·다른 태스크·임계구역·하드웨어 FIFO·프레임 큐는 모델 밖이다.", "",
             "| 가정 제어 CPU μs | 우선순위 | 모델 최대 응답 μs | 시작 지연 μs | byte 큐 최대 | byte 유실 | 마감 초과 | 건너뛴 주기 |",
             "|---:|---|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        lines.append(f"| {r['control_cpu_us']} | {r['priority']} | {r['model_max_response_us']} | "
                     f"{r['model_max_start_delay_us']} | {r['model_byte_queue_max']} | "
                     f"{r['model_byte_drops']} | {r['model_deadline_misses']} | {r['model_skipped_releases']} |")
    (output / "assumed_model.md").write_text('\n'.join(lines) + '\n', encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="results/thought_experiment")
    args = parser.parse_args()
    run_sweep(args.output)
    print(f"ASSUMED MODEL ONLY: {Path(args.output).resolve()}")
