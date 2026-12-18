import pytest

from sqllab.backups import Backup, BrokenChain, build_chain


def full(last, checkpoint):
    return Backup(f"full{last}", "full", checkpoint, last, checkpoint, None)


def diff(last, base):
    return Backup(f"diff{last}", "diff", base, last, last - 1, base)


def log(first, last):
    return Backup(f"log{last}", "log", first, last, 0, None)


def paths(chain):
    return [b.path for b in chain]


def test_full_then_every_log():
    assert paths(build_chain([log(20, 30), full(12, 10), log(5, 20)])) == ["full12", "log20", "log30"]


def test_differential_replaces_the_logs_it_covers():
    files = [full(12, 10), log(5, 20), diff(25, base=10), log(20, 30), log(30, 40)]
    assert paths(build_chain(files)) == ["full12", "diff25", "log30", "log40"]


def test_differential_of_an_older_full_is_ignored():
    files = [full(12, 10), diff(25, base=10), full(42, 40), log(30, 50)]
    assert paths(build_chain(files)) == ["full42", "log50"]


def test_newest_differential_wins():
    files = [full(12, 10), diff(25, base=10), diff(35, base=10), log(30, 50)]
    assert paths(build_chain(files)) == ["full12", "diff35", "log50"]


def test_missing_log_is_an_error_not_a_shorter_restore():
    with pytest.raises(BrokenChain, match="log40"):
        build_chain([full(12, 10), log(5, 20), log(30, 40)])


def test_no_full_backup():
    with pytest.raises(BrokenChain, match="no full"):
        build_chain([log(5, 20)])
