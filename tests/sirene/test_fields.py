import json
from importlib import import_module
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlsplit

import pandas as pd
import pytest
import requests

import pynsee.sirene._clean_data as clean
import pynsee.utils.save_df as cache
from pynsee.sirene import SireneDataFrame, get_sirene_data, search_sirene
from pynsee.sirene._request_sirene import _request_sirene


@pytest.fixture
def api(monkeypatch, tmp_path):
    session = MagicMock()
    for module in ("_request_sirene", "get_sirene_data"):
        monkeypatch.setattr(
            import_module(f"pynsee.sirene.{module}"),
            "PynseeAPISession",
            session,
        )
    monkeypatch.setattr(cache, "_create_insee_folder", lambda: str(tmp_path))
    monkeypatch.setattr(clean, "get_activity_list", lambda _: pytest.fail())
    _request_sirene.cache_clear()
    yield session.return_value.__enter__.return_value.request_insee
    _request_sirene.cache_clear()


def response(status=200, **body):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps(body).encode()
    return result


def queries(api):
    return [
        parse_qs(urlsplit(call.kwargs["api_url"]).query)
        for call in api.call_args_list
    ]


def test_search_active_establishments(api):
    def establishment(code, unit, site):
        return {
            "adresseEtablissement": {"codePostalEtablissement": code},
            "uniteLegale": {"etatAdministratifUniteLegale": unit},
            "periodesEtablissement": [
                {"dateFin": None, "etatAdministratifEtablissement": site},
                {
                    "dateFin": "2022-01-01",
                    "etatAdministratifEtablissement": "A",
                },
            ],
        }

    api.return_value = response(
        header={},
        etablissements=[
            establishment("75001", "A", "A"),
            establishment("75002", "C", "A"),
            establishment("75003", "A", "F"),
        ],
    )
    df = search_sirene("siren", "123456789", fields="codePostalEtablissement")
    assert queries(api)[0]["champs"] == [
        "codePostalEtablissement,etatAdministratifUniteLegale,"
        "etatAdministratifEtablissement"
    ]
    assert isinstance(df, SireneDataFrame)
    assert df.to_dict("list") == {"codePostalEtablissement": ["75001"]}


def test_search_active_units(api):
    state = "etatAdministratifUniteLegale"
    api.return_value = response(
        header={},
        unitesLegales=[
            {"periodesUniteLegale": [{state: s, "dateFin": None}]}
            for s in ("A", "C")
        ],
    )
    df = search_sirene("siren", "123*", kind="siren", fields=[state])
    assert queries(api)[0]["champs"] == [state]
    assert df.to_dict("list") == {state: ["A"]}


def test_missing_period_end_is_not_an_open_period(api):
    state = "etatAdministratifUniteLegale"
    api.return_value = response(
        header={},
        unitesLegales=[
            {
                "siren": "123",
                "periodesUniteLegale": [
                    {state: "A", "dateFin": None},
                    {state: "A"},
                ],
            }
        ],
    )
    with pytest.raises(ValueError, match="period"):
        search_sirene("siren", "123*", kind="siren", fields="siren")


def test_group_and_activity_label(api, monkeypatch):
    group = "identificationSimplifieeUniteLegale"
    code = "activitePrincipaleUniteLegale"
    state = "etatAdministratifUniteLegale"
    period = {"dateFin": None, state: "A", code: "01.64Z"}
    api.return_value = response(
        header={},
        unitesLegales=[{"siren": "123", "periodesUniteLegale": [period]}],
    )
    naf = pd.DataFrame({"NAF5": ["01.64Z"], "TITLE_NAF5_FR": ["Example"]})
    monkeypatch.setattr(clean, "get_activity_list", lambda _: naf)
    df = search_sirene("siren", "123*", kind="siren", fields=group)
    assert group in queries(api)[0]["champs"][0].split(",")
    assert df[state].tolist() == ["A"]
    assert df[code + "Libelle"].tolist() == ["Example"]


def test_pagination_without_identifier(api):
    # Two establishments, neither identifiable from the selected fields.
    item = {
        "periodesEtablissement": [
            {"dateFin": None, "enseigne1Etablissement": "A"},
            {"dateFin": "2020-01-01", "enseigne1Etablissement": "B"},
        ]
    }
    api.side_effect = [
        response(
            header={"curseur": "*", "curseurSuivant": "a+/="},
            etablissements=[item, item],
        ),
        response(
            header={"curseur": "a+/=", "curseurSuivant": "a+/="},
            etablissements=[item],
        ),
    ]
    df = search_sirene(
        "siren",
        "123*",
        fields="enseigne1Etablissement",
        closed=True,
        number=1001,
    )
    first, second = queries(api)
    assert first["champs"] == second["champs"] == ["enseigne1Etablissement"]
    assert first["q"] == second["q"]
    assert first["curseur"] == ["*"]
    assert second["curseur"] == ["a+/="]
    assert first["nombre"] == ["1000"]
    assert second["nombre"] == ["999"]
    assert len(df) == 6


def test_selection_cache_and_refresh(api):
    api.side_effect = [
        response(header={}, etablissements=[{"siren": "123", "nic": "01"}]),
        response(header={}, etablissements=[{"siren": "123"}]),
        response(header={}, etablissements=[{"nic": "01"}]),
        response(header={}, etablissements=[{"siren": "456"}]),
    ]

    def search(**kwargs):
        return search_sirene(
            "siren", "1*", closed=True, activity=False, **kwargs
        )

    assert set(search()) == {"siren", "nic"}
    assert set(search(fields=None)) == {"siren", "nic"}
    assert "champs" not in queries(api)[0]
    df = search(fields=["siren", "siren"])
    assert df.to_dict("list") == {"siren": ["123"]}
    assert search(fields="nic").to_dict("list") == {"nic": ["01"]}
    pd.testing.assert_frame_equal(df, search(fields="siren"))
    assert api.call_count == 3
    assert search(fields="siren", update=True).siren.tolist() == ["456"]
    assert search(fields="siren").siren.tolist() == ["456"]
    with pytest.raises(ValueError):
        search(fields="['siren']")
    assert api.call_count == 4


@pytest.mark.parametrize(
    "empty", [response(404), response(header={}, etablissements=[])]
)
def test_refresh_does_not_restore_stale_rows(api, empty):
    api.side_effect = [
        response(header={}, etablissements=[{"siren": "123"}]),
        response(503),
        empty,
        empty,
    ]

    def search(**kwargs):
        return search_sirene(
            "siren", "123*", fields="siren", closed=True, **kwargs
        )

    assert len(search()) == 1
    with pytest.raises(requests.HTTPError):
        search(update=True)
    assert len(search()) == 1
    assert search(update=True).empty
    assert search().empty
    assert api.call_count == 4


def test_empty_refresh_after_cache_read_error(api, tmp_path, monkeypatch):
    siret = "12345678900002"
    empty = response(header={}, etablissements=[])
    api.side_effect = [
        response(header={}, etablissements=[{"siret": siret}]),
        empty,
        empty,
    ]

    def search():
        return search_sirene("siren", "123*", fields="siret", closed=True)

    def fail_read(*args, **kwargs):
        raise OSError("Temporary cache read failure")

    assert search().siret.tolist() == [siret]
    (entry,) = tmp_path.glob("*.parquet")
    assert pd.read_parquet(entry).siret.tolist() == [siret]

    # Leave the valid file intact so a stale entry would be readable again.
    with monkeypatch.context() as patch:
        patch.setattr(pd, "read_parquet", fail_read)
        patch.setattr(pd, "read_pickle", fail_read)
        with pytest.warns(UserWarning):
            assert search().empty

    assert search().empty
    assert not entry.exists()
    assert api.call_count == 3


def test_get_fields_multiple_identifiers(api):
    api.side_effect = [
        response(uniteLegale={"siren": "123456789"}),
        response(
            etablissement={
                "siren": "123456789",
                "uniteLegale": {"sigleUniteLegale": "ABC"},
            }
        ),
    ]
    df = get_sirene_data(
        ["123 456 789", "12345678900001"], fields="siren, sigleUniteLegale"
    )
    assert [
        urlsplit(c.kwargs["api_url"]).path.split("/")[-2]
        for c in api.call_args_list
    ] == ["siren", "siret"]
    assert queries(api) == [{"champs": ["siren,sigleUniteLegale"]}] * 2
    assert isinstance(df, SireneDataFrame)
    assert df.siren.tolist() == ["123456789"] * 2
    assert pd.isna(df.sigleUniteLegale[0])
    assert df.sigleUniteLegale[1] == "ABC"


@pytest.mark.parametrize(
    "fields", ["", [], "siren,", ["  "], ["a&nombre=2"], [1], 42]
)
def test_invalid_fields(api, fields):
    with pytest.raises((TypeError, ValueError), match="^fields"):
        search_sirene("siren", "123*", fields=fields)
    with pytest.raises((TypeError, ValueError), match="^fields"):
        get_sirene_data("123456789", fields=fields)
    api.assert_not_called()


def test_get_without_selection_keeps_fallback(api):
    api.side_effect = [
        response(404, header={}),
        response(uniteLegale={"siren": "123456789"}),
    ]
    df = get_sirene_data("123456789")
    assert queries(api) == [{}, {}]
    assert df.siren.tolist() == ["123456789"]


def test_missing_identifier_and_missing_field(api):
    api.side_effect = [
        response(404),
        response(uniteLegale={"siren": "123456789"}),
    ]
    df = get_sirene_data(
        "123456788", "123456789", fields=("siren", "sigleUniteLegale")
    )
    assert df.to_dict("list") == {"siren": ["123456789"]}


def test_selection_errors(api):
    api.return_value = response(400)
    with pytest.raises(requests.HTTPError):
        get_sirene_data("123456789", fields="unknown")
    with pytest.raises(requests.HTTPError):
        search_sirene("siren", "123*", fields="unknown")
    assert api.call_count == 2


def test_failed_page_is_not_cached(api):
    page = response(
        header={"curseur": "*", "curseurSuivant": "next"},
        etablissements=[{"siren": "123"}],
    )
    api.side_effect = [page, response(503), response(404)]

    def search():
        return search_sirene(
            "siren", "123*", fields="siren", number=2000, closed=True
        )

    with pytest.raises(requests.HTTPError):
        search()
    assert search().empty
    assert api.call_count == 3
