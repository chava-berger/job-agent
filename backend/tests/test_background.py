def test_recover_interrupted(profile_client):
    """Work cut off by a reload/stop is closed out on the next startup instead of staying 'running' forever."""
    from app.background import recover_interrupted
    from app.db import SessionLocal
    from app.models import Application, Job, ScanRun
    with SessionLocal() as db:
        job = Job(title="t", company="c", url="u", description="d" * 40, source="manual")
        db.add(job)
        db.flush()
        db.add_all([ScanRun(trigger="manual"), Application(job_id=job.id, status="submitting", history=[])])
        db.commit()
    recover_interrupted()
    with SessionLocal() as db:
        run = db.query(ScanRun).one()
        app = db.query(Application).one()
        assert run.finished_at is not None and "הופסקה" in run.errors[0]
        assert app.status == "approved" and app.history[-1]["status"] == "approved"


def test_scan_and_submit_do_not_use_starlette_background_tasks():
    """BackgroundTasks block uvicorn shutdown, so a --reload during a scan hung the whole server."""
    import inspect

    from app.routers import applications, search
    for mod in (search, applications):
        assert "BackgroundTasks" not in inspect.getsource(mod)


def test_scheduler_runs_in_one_process_only(tmp_path):
    import subprocess
    import sys

    from app import scheduler
    lock = tmp_path / "scheduler.lock"
    code = ("import fcntl,sys,time; f=open(sys.argv[1],'a+'); fcntl.flock(f.fileno(), fcntl.LOCK_EX|fcntl.LOCK_NB);"
            "print('locked', flush=True); time.sleep(30)")
    other = subprocess.Popen([sys.executable, "-c", code, str(lock)], stdout=subprocess.PIPE, text=True)
    try:
        assert other.stdout.readline().strip() == "locked"
        assert scheduler._single_instance(lock) is False  # another process holds it
    finally:
        other.kill()
        other.wait()
    assert scheduler._single_instance(lock) is True
