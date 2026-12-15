from farm.devices.runner import HELD, PASSED, Job, Runner


def test_stops_survive_history_limit_and_respect_scope():
    runner = Runner()
    for i, status in enumerate([HELD, HELD, HELD, PASSED, PASSED]):
        job = Job(id=str(i), scenario_key="test", scenario_name="Test", serial="b" if i == 1 else "a",
                  device_name="demo", params={}, status=status, held_at=12.0 if status == HELD else None,
                  batch="second" if i == 2 else "first")
        runner.jobs[job.id] = job
        runner.order.append(job.id)
    assert [j["id"] for j in runner.list_jobs(limit=1)] == ["4"]
    assert [j["id"] for j in runner.list_jobs(limit=1, include_held=True)] == ["4", "2", "1", "0"]
    assert [j["id"] for j in runner.list_jobs(1, "a", "first", include_held=True)] == ["4", "0"]
    counts, episodes = runner.status_snapshot()
    assert counts[HELD] == len(episodes) == 3
    assert episodes == [("0", 12.0), ("1", 12.0), ("2", 12.0)]
    runner.jobs["0"].status = PASSED
    runner.jobs["1"].held_at = 15.0
    assert runner.status_snapshot()[1] == [("1", 15.0), ("2", 12.0)]
