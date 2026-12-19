import subprocess
import sys

from synthgen.seeding import derive_seed, rng_for


def draw(master, *parts, n=5):
    rng = rng_for(master, *parts)
    return [rng.random() for _ in range(n)]


def test_same_inputs_give_same_stream():
    assert draw(1, "clients", "name") == draw(1, "clients", "name")


def test_different_master_seed_changes_stream():
    assert draw(1, "clients", "name") != draw(2, "clients", "name")


def test_different_table_or_column_changes_stream():
    base = draw(1, "clients", "name")
    assert base != draw(1, "matters", "name")
    assert base != draw(1, "clients", "status")


def test_streams_are_independent_of_creation_order():
    a_first = (draw(7, "a", "x"), draw(7, "b", "x"))
    b_first = (draw(7, "b", "x"), draw(7, "a", "x"))
    assert a_first == tuple(reversed(b_first))


def test_part_boundaries_matter():
    assert derive_seed(1, "ab", "c") != derive_seed(1, "a", "bc")


def test_stable_across_processes_despite_hash_randomization():
    code = "from synthgen.seeding import derive_seed; print(derive_seed(42, 'clients', 'name'))"
    runs = {
        subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                       check=True, env={"PYTHONHASHSEED": str(seed), "PATH": ""}).stdout
        for seed in (1, 2, 3)
    }
    assert len(runs) == 1
    assert str(derive_seed(42, "clients", "name")) == runs.pop().strip()
