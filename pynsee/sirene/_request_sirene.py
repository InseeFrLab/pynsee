# Copyright : INSEE, 2021

import pandas as pd
from requests import HTTPError
import math
from functools import lru_cache
from urllib.parse import quote

from pynsee.utils.requests_session import PynseeAPISession
from pynsee.sirene._make_dataframe import _make_dataframe

import logging

logger = logging.getLogger(__name__)


@lru_cache(maxsize=None)
def _request_sirene(query, kind, number=1001):
    return _fetch_sirene(query, kind, number)


def _check_response(response):
    response.raise_for_status()
    if response.status_code != 200:
        raise HTTPError("Unexpected SIRENE response", response=response)


def _read_page(response, main_key, check_active):
    page = response.json()
    if check_active:
        # After concatenation, a missing dateFin would look just like the
        # explicit null marking a current period.
        establishment = main_key == "etablissements"
        entity = "Etablissement" if establishment else "UniteLegale"
        for item in page[main_key]:
            periods = item.get("periodes" + entity)
            if not periods or any(
                "dateFin" not in period
                or "etatAdministratif" + entity not in period
                for period in periods
            ):
                raise ValueError("SIRENE response lacks active period data")
            if (
                establishment
                and "etatAdministratifUniteLegale"
                not in item.get("uniteLegale", {})
            ):
                raise ValueError("SIRENE response lacks legal unit status")
    return page


def _fetch_sirene(query, kind, number, fields=None, check_active=False):

    if kind == "siren":
        main_key = "unitesLegales"
    elif kind == "siret":
        main_key = "etablissements"
    else:
        raise ValueError("!!! kind should be among : siren siret !!!")

    INSEE_api_sirene_siren = "https://api.insee.fr/api-sirene/3.11"
    number_query_limit = 1000

    number_query = min(number_query_limit, number)

    n_query_total = math.ceil(number / number_query_limit)
    i_query = 1
    query_number = "{}/{}".format(i_query, n_query_total)

    main_query = INSEE_api_sirene_siren + "/" + kind + query

    if fields is not None:
        main_query += "&champs=" + ",".join(fields)

    link = main_query + "&nombre={}".format(number_query)

    if number > number_query_limit:
        link = link + "&curseur=*"

    with PynseeAPISession() as session:
        request = session.request_insee(
            api_url=link,
            file_format="application/json;charset=utf-8",
        )

    list_dataframe = []

    request_status = request.status_code
    if fields is not None and request_status != 404:
        _check_response(request)

    if request_status == 200:
        data_request = _read_page(request, main_key, check_active)
        if fields is not None and not data_request[main_key]:
            return None

        data_request_1 = _make_dataframe(data_request, main_key, "1")

        # A selection can omit both IDs or repeat the same SIREN for
        # several establishments. Count entities before expanding periods.
        if fields is not None:
            df_nrows = len(data_request[main_key])
        elif "siret" in data_request_1.columns:
            df_nrows = len(data_request_1.siret.unique())
        elif "siren" in data_request_1.columns:
            df_nrows = len(data_request_1.siren.unique())
        else:
            df_nrows = len(data_request_1.index.unique())

        list_dataframe.append(data_request_1)

        list_header_keys = list(data_request["header"].keys())

        if "curseur" in list_header_keys:
            cursor = data_request["header"]["curseur"]
            following_cursor = data_request["header"]["curseurSuivant"]

            #  & (i_query < query_limit)
            while (
                (following_cursor != cursor)
                & (request_status == 200)
                & (df_nrows < number)
            ):
                i_query += 1
                query_number = "{}/{}".format(i_query, n_query_total)

                page_size = number_query_limit
                if fields is not None:
                    page_size = min(page_size, number - df_nrows)
                    following_cursor = quote(following_cursor, safe="")
                new_query = (
                    main_query
                    + "&nombre={}".format(page_size)
                    + "&curseur="
                    + following_cursor
                )

                with PynseeAPISession() as session:
                    request_new = session.request_insee(
                        api_url=new_query,
                        file_format="application/json;charset=utf-8",
                    )

                request_status = request_new.status_code
                if fields is not None:
                    # Do not cache a partial result if a later page fails.
                    _check_response(request_new)

                if request_status == 200:
                    data_request_new = _read_page(
                        request_new, main_key, check_active
                    )
                    cursor = data_request_new["header"]["curseur"]
                    following_cursor = data_request_new["header"][
                        "curseurSuivant"
                    ]

                    if len(data_request_new[main_key]) > 0:
                        df = _make_dataframe(
                            data_request_new, main_key, query_number
                        )

                        if fields is not None:
                            df_nrows += len(data_request_new[main_key])
                        elif "siret" in df.columns:
                            df_nrows += len(df.siret.unique())
                        elif "siren" in df.columns:
                            df_nrows += len(df.siren.unique())
                        else:
                            df_nrows += len(df.index.unique())

                        list_dataframe.append(df)
                    else:
                        logger.debug(
                            "{} - No more data found".format(query_number)
                        )

                    if cursor == following_cursor:
                        i_query += 1
                        query_number = "{}/{}".format(i_query, n_query_total)
                        logger.debug(
                            "{} - No more data found".format(query_number)
                        )

                    if df_nrows == number:
                        logger.warning(
                            "maximum reached, "
                            "increase value of number argument !"
                        )

        data_final = pd.concat(list_dataframe)

        if "siret" in data_final.columns:
            sirenCol = "siret"
        elif "siren" in data_final.columns:
            sirenCol = "siren"
        else:
            sirenCol = None

        if sirenCol is not None:
            if len(data_final[sirenCol].unique()) == number_query_limit:
                logger.warning(
                    "The query reached maximum item limit, "
                    "please change argument number to get more than "
                    f"{number_query_limit} different {sirenCol}"
                )

        return data_final
    else:
        logger.error(request.text)
        return None
