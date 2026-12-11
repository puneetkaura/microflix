from merge_production_dotenvs_in_dotenv import merge


def test_merge_production_env_files(tmp_path):
    django_env = tmp_path / ".django"
    postgres_env = tmp_path / ".postgres"
    django_env.write_text("DJANGO_DEBUG=False")
    postgres_env.write_text("POSTGRES_DB=microflix")
    output = tmp_path / ".env"

    merge(output, [django_env, postgres_env])

    assert output.read_text().splitlines() == [
        "DJANGO_DEBUG=False",
        "POSTGRES_DB=microflix",
    ]
