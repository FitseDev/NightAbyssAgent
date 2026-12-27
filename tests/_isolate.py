"""Imported FIRST by test modules that use NightAbyssAgent code: points HOME at a throwaway directory before any
NightAbyssAgent module is imported, so a test run can never read or modify your real data
(~/.local/share/nightabyss, .env, folders)."""
import os
import tempfile

if not os.environ.get("NIGHTABYSS_TEST_HOME"):
    _d = tempfile.mkdtemp(prefix="nightabyss-test-home-")
    os.environ.update(NIGHTABYSS_TEST_HOME=_d, HOME=_d, GEMINI_API_KEY="test-key")
    for _k in ("NIGHTABYSS_VAULT", "NIGHTABYSS_ROOTS", "NIGHTABYSS_MEMORY", "NIGHTABYSS_PERSONA"):
        os.environ.pop(_k, None)


def assert_isolated(core):
    """Refuse to run if the app was somehow bound to a non-temporary data folder."""
    if not str(core.DATA_DIR).startswith(tempfile.gettempdir()):
        raise RuntimeError(f"Refusing to run tests against real data: {core.DATA_DIR}")
