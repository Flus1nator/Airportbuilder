"""Startpunkt der fertigen Programme."""
from run_airportbuilder import system_libraries


def test_other_programs_get_the_system_libraries():
    env = {"LD_LIBRARY_PATH": "/app/_internal"}
    system_libraries(env)
    assert "LD_LIBRARY_PATH" not in env
    env = {"LD_LIBRARY_PATH": "/app/_internal:/eigene", "LD_LIBRARY_PATH_ORIG": "/eigene"}
    system_libraries(env)
    assert env == {"LD_LIBRARY_PATH": "/eigene", "LD_LIBRARY_PATH_ORIG": "/eigene"}
