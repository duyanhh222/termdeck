import tomllib

from termdeck import tomlw


def test_roundtrip():
    data = {"a": 1, "s": 'x "q" é', "flag": True, "lst": [1, 2],
            "sec": {"k": "v", "f": 1.5}, "host": [{"id": "1", "port": 22}, {"id": "2"}]}
    assert tomllib.loads(tomlw.dumps(data)) == data
