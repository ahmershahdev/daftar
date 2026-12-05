from config.env import load_dotenv


def test_load_dotenv_reads_values_without_overriding_the_environment(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n\nDAFTAR_T_PLAIN=one\nDAFTAR_T_QUOTED=\"two words\"\nexport DAFTAR_T_EXPORT='three'\n"
        "DAFTAR_T_SET=from-file\nDAFTAR_T_EQUALS=a=b=c\nnot a pair\n",
        encoding="utf-8",
    )
    for key in ("PLAIN", "QUOTED", "EXPORT", "EQUALS"):
        monkeypatch.delenv(f"DAFTAR_T_{key}", raising=False)
    monkeypatch.setenv("DAFTAR_T_SET", "from-environment")
    load_dotenv(env_file)
    import os

    assert os.environ["DAFTAR_T_PLAIN"] == "one"
    assert os.environ["DAFTAR_T_QUOTED"] == "two words"
    assert os.environ["DAFTAR_T_EXPORT"] == "three"
    assert os.environ["DAFTAR_T_EQUALS"] == "a=b=c"
    assert os.environ["DAFTAR_T_SET"] == "from-environment"
    for key in ("PLAIN", "QUOTED", "EXPORT", "EQUALS"):
        monkeypatch.delenv(f"DAFTAR_T_{key}")


def test_missing_file_is_ignored(tmp_path):
    load_dotenv(tmp_path / "absent.env")
