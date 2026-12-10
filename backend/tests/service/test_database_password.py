from service.settings import RunServiceSettings


def test_the_password_comes_from_the_projects_env_not_the_url():
    s = RunServiceSettings.from_env({"DATABASE_URL": "postgresql://hippo@hippo-db:5432/hippo",
                                     "HIPPO_DB_PASSWORD": "s3cret/@x"})
    assert s.database_password == "s3cret/@x"
    assert s.database() == "postgresql://hippo:s3cret%2F%40x@hippo-db:5432/hippo"  # URL-safe


def test_database_password_wins_and_a_url_with_its_own_password_is_kept():
    env = {"DATABASE_URL": "postgresql://hippo:inline@db/hippo", "DATABASE_PASSWORD": "a", "HIPPO_DB_PASSWORD": "b"}
    s = RunServiceSettings.from_env(env)
    assert s.database_password == "a" and s.database() == "postgresql://hippo:inline@db/hippo"


def test_sqlite_and_no_password_are_unchanged():
    assert RunServiceSettings().database() == "sqlite:///.runs-data/runs.db"
    url = "postgresql://hippo@db/hippo"
    assert RunServiceSettings.from_env({"DATABASE_URL": url}).database() == url
