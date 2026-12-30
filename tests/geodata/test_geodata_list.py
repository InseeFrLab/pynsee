from unittest.mock import patch

import pandas as pd
import pytest
from geopandas import GeoDataFrame
from shapely.geometry import Point

from pynsee.geodata._add_insee_dep import _add_insee_dep_region
from pynsee.geodata.get_geodata_list import get_geodata_list


@pytest.mark.filterwarnings("error:The inplace keyword in DataFrame.rename")
@patch("pynsee.geodata.get_geodata_list._get_full_list_wfs")
def test_geodata_list_renames_wfs_name(fetch):
    fetch.return_value = pd.DataFrame({"Name": ["commune", "commune"]})
    result = get_geodata_list.__wrapped__()

    assert result["Identifier"].tolist() == ["commune"]
    assert "Name" not in result


@patch("pynsee.geodata._add_insee_dep._get_geodata_with_backup")
def test_region_uses_renamed_department_geometry(fetch):
    fetch.return_value = GeoDataFrame(
        {"code_insee": ["75"], "code_insee_de_la_region": ["11"]},
        geometry=[Point(1, 2)],
        crs=3857,
    )
    regions = pd.DataFrame(
        {"cleabs": ["REGION1"], "insee_reg": ["11"], "code_insee": ["11"]}
    )

    result = _add_insee_dep_region(regions)
    assert result["insee_dep_geometry"].iloc[0] == Point(1, 2)
    assert result["code_insee"].tolist() == ["11"]
