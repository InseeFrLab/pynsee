from unittest.mock import patch

import pytest

from pynsee.localdata.get_area_list import get_area_list


@pytest.mark.filterwarnings("error:The inplace keyword in DataFrame.rename")
@patch("pynsee.localdata.get_area_list.PynseeAPISession")
def test_area_list_renames_columns(session):
    client = session.return_value.__enter__.return_value
    client.request_insee.return_value.json.return_value = [
        {"code": "01", "intitule": "Guadeloupe"}
    ]
    result = get_area_list.__wrapped__(area="regions")

    assert result.to_dict("records") == [{"CODE": "01", "TITLE": "Guadeloupe"}]
