from src.sqlrun import run_sql_file


def test_clickhouse_alive(client):
    assert client.command("SELECT 1") == 1


def test_run_sql_file_substitutes_db(client, tmp_path):
    f = tmp_path / "t.sql"
    f.write_text("CREATE TABLE IF NOT EXISTS {mart}.t (x UInt8) ENGINE=Memory; INSERT INTO {mart}.t VALUES (7);")
    run_sql_file(client, f, mart="test_mart")
    assert client.command("SELECT x FROM test_mart.t") == 7


def test_run_sql_file_skips_empty_and_comment_chunks(client, tmp_path):
    f = tmp_path / "c.sql"
    f.write_text("-- header\n;\n;\nCREATE TABLE IF NOT EXISTS {mart}.c (x UInt8) ENGINE=Memory;\n-- trailing comment\n")
    run_sql_file(client, f, mart="test_mart")
    assert client.command("SELECT count() FROM system.tables WHERE database='test_mart' AND name='c'") == 1
