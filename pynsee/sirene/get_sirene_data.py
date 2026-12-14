# -*- coding: utf-8 -*-
# Copyright : INSEE, 2021

import logging
import re
from functools import lru_cache

import pandas as pd
from requests import RequestException

from pynsee.utils.requests_session import PynseeAPISession
from pynsee.utils._make_dataframe_from_dict import _make_dataframe_from_dict
from pynsee.utils.HiddenPrints import HiddenPrints

from ._fields import normalize_fields
from .sirenedataframe import SireneDataFrame


logger = logging.getLogger(__name__)


@lru_cache(maxsize=None)
def _warning_get_data():
    logger.warning(
        "This function may return personal data, please check and comply "
        "with the legal framework relating to personal data protection !"
    )


def get_sirene_data(*id, fields=None):
    """Get data about one or several companies from siren or siret identifiers

    Args:
        *id: SIREN or SIRET identifiers, individually or in lists or Series.
        fields (str, list or tuple, optional): Comma-separated SIRENE names
            or a sequence of names to download using ``champs``. By default
            all fields are returned. For mixed identifiers use names supported
            by both endpoints. Include identifiers explicitly to keep them.

    Notes:
        SIRENE expands field groups and includes period dates for historical
        variables. A field absent from every response has no column. Unknown
        names raise an HTTP error. With a selection, use nine or fourteen
        digits. Invalid identifiers and those returning HTTP 404 are skipped.
        If none are found, the function raises ValueError.
        This function may return personal data, please check and comply with the legal framework relating to personal data protection

    Examples:
        >>> from pynsee.sirene import get_sirene_data
        >>> df = get_sirene_data("552081317", "32227167700021")
        >>> df = get_sirene_data("552081317", fields=["siren", "dateCreationUniteLegale"])
        >>> df = get_sirene_data(['32227167700021', '26930124800077'])
    """

    if fields is not None:
        fields = normalize_fields(fields)

    list_ids = []

    for i in range(len(id)):
        if isinstance(id[i], list):
            list_ids += id[i]
        elif isinstance(id[i], pd.core.series.Series):
            list_ids += id[i].to_list()
        elif isinstance(id[i], str):
            list_ids += [id[i]]
        else:
            list_ids += [str(id[i])]

    list_data = []

    for sid in list_ids:
        identifier = re.sub(r"\s+", "", str(sid))
        kinds = ["siret", "siren"]
        if fields is not None:
            # A 400 may reject the selection. Do not retry on another endpoint.
            if not re.fullmatch(r"[0-9]{9}([0-9]{5})?", identifier):
                continue
            kinds = ["siren" if len(identifier) == 9 else "siret"]
        for kind in kinds:
            if kind == "siren":
                main_key = "uniteLegale"
            elif kind == "siret":
                main_key = "etablissement"

            INSEE_api_sirene = "https://api.insee.fr/api-sirene/3.11/" + kind
            link = INSEE_api_sirene + "/" + identifier
            if fields is not None:
                link += "?champs=" + ",".join(fields)

            try:
                with HiddenPrints():
                    with PynseeAPISession() as session:
                        request = session.request_insee(
                            api_url=link,
                            file_format="application/json;charset=utf-8",
                            raise_if_not_ok=True,
                        )

                    if fields is not None:
                        if request.status_code == 404:
                            continue
                        request.raise_for_status()
                    data_request = request.json()
                try:
                    data = data_request[main_key]
                except Exception:
                    main_key_list = [
                        key
                        for key in list(data_request.keys())
                        if key != "header"
                    ]
                    main_key = main_key_list[0]
                    data = data_request[main_key]

                data_final = _make_dataframe_from_dict(data)
            except RequestException as e:
                if fields is not None or e.response.status_code == 401:
                    raise
            except Exception:
                if fields is not None:
                    raise
            else:
                list_data.append(data_final)
                break

    if list_data:
        data_final = pd.concat(list_data).reset_index(drop=True)

        _warning_get_data()

        return SireneDataFrame(data_final)

    raise ValueError("!!! No data found for the provided identifiers !!!")
