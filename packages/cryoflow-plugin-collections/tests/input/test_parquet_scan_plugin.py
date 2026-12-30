"""Tests for ParquetScanPlugin."""

from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl
from returns.result import Failure, Success

from cryoflow_plugin_collections.input.parquet_scan import ParquetScanPlugin

FIXTURES_DIR = Path(__file__).parent.parent / 'fixtures'


class TestParquetScanPlugin:
    """Tests for ParquetScanPlugin."""

    def test_execute_returns_lazyframe(self, tmp_path: Path) -> None:
        """Test that execute returns a LazyFrame."""
        parquet_path = tmp_path / 'input.parquet'
        df = pl.DataFrame({'value': [1, 2, 3], 'name': ['a', 'b', 'c']})
        df.write_parquet(parquet_path)
        plugin = ParquetScanPlugin({'input_path': str(parquet_path)}, tmp_path)

        result = plugin.execute()

        assert isinstance(result, Success)
        assert isinstance(result.unwrap(), pl.LazyFrame)

    def test_execute_data_correctness(self, tmp_path: Path) -> None:
        """Test that execute returns correct data."""
        parquet_path = tmp_path / 'input.parquet'
        df = pl.DataFrame({'value': [10, 20, 30], 'name': ['a', 'b', 'c']})
        df.write_parquet(parquet_path)
        plugin = ParquetScanPlugin({'input_path': str(parquet_path)}, tmp_path)

        result = plugin.execute()

        assert isinstance(result, Success)
        lazy_result = result.unwrap()
        assert isinstance(lazy_result, pl.LazyFrame)
        collected = lazy_result.collect()
        assert collected.to_dict(as_series=False) == {
            'value': [10, 20, 30],
            'name': ['a', 'b', 'c'],
        }

    def test_execute_missing_input_path(self, tmp_path: Path) -> None:
        """Test error when input_path option is missing."""
        plugin = ParquetScanPlugin({}, tmp_path)

        result = plugin.execute()

        assert isinstance(result, Failure)
        assert isinstance(result.failure(), ValueError)
        assert 'input_path' in str(result.failure())

    def test_execute_file_not_found(self, tmp_path: Path) -> None:
        """Test error when input file does not exist."""
        plugin = ParquetScanPlugin({'input_path': str(tmp_path / 'nonexistent.parquet')}, tmp_path)

        result = plugin.execute()

        assert isinstance(result, Failure)
        assert isinstance(result.failure(), FileNotFoundError)

    def test_execute_with_relative_path(self) -> None:
        """Test that relative paths are resolved relative to config_dir."""
        with TemporaryDirectory() as tmpdir:
            config_dir = Path(tmpdir) / 'config'
            config_dir.mkdir()
            data_dir = config_dir / 'data'
            data_dir.mkdir()
            parquet_path = data_dir / 'input.parquet'
            pl.DataFrame({'value': [1, 2, 3]}).write_parquet(parquet_path)
            plugin = ParquetScanPlugin({'input_path': 'data/input.parquet'}, config_dir)

            result = plugin.execute()

            assert isinstance(result, Success)
            assert isinstance(result.unwrap(), pl.LazyFrame)

    def test_dry_run_returns_schema(self, tmp_path: Path) -> None:
        """Test successful dry_run returns schema dict."""
        parquet_path = tmp_path / 'input.parquet'
        df = pl.DataFrame({'value': [1, 2, 3], 'name': ['a', 'b', 'c']})
        df.write_parquet(parquet_path)
        plugin = ParquetScanPlugin({'input_path': str(parquet_path)}, tmp_path)

        result = plugin.dry_run()

        assert isinstance(result, Success)
        schema = result.unwrap()
        assert isinstance(schema, dict)
        assert schema['value'] == pl.Int64()
        assert schema['name'] == pl.String()

    def test_dry_run_missing_input_path(self, tmp_path: Path) -> None:
        """Test dry_run error when input_path option is missing."""
        plugin = ParquetScanPlugin({}, tmp_path)

        result = plugin.dry_run()

        assert isinstance(result, Failure)
        assert isinstance(result.failure(), ValueError)
        assert 'input_path' in str(result.failure())

    def test_dry_run_file_not_found(self, tmp_path: Path) -> None:
        """Test dry_run error when input file does not exist."""
        plugin = ParquetScanPlugin({'input_path': str(tmp_path / 'nonexistent.parquet')}, tmp_path)

        result = plugin.dry_run()

        assert isinstance(result, Failure)
        assert isinstance(result.failure(), FileNotFoundError)

    def test_dry_run_with_relative_path(self) -> None:
        """Test dry_run with relative paths resolved relative to config_dir."""
        with TemporaryDirectory() as tmpdir:
            config_dir = Path(tmpdir) / 'config'
            config_dir.mkdir()
            data_dir = config_dir / 'data'
            data_dir.mkdir()
            parquet_path = data_dir / 'input.parquet'
            pl.DataFrame({'value': [1, 2, 3]}).write_parquet(parquet_path)
            plugin = ParquetScanPlugin({'input_path': 'data/input.parquet'}, config_dir)

            result = plugin.dry_run()

            assert isinstance(result, Success)
            assert isinstance(result.unwrap(), dict)

    def test_name(self, tmp_path: Path) -> None:
        """Test plugin name."""
        plugin = ParquetScanPlugin({}, tmp_path)

        assert plugin.name == 'parquet_scan'

    def test_execute_input_path_not_str(self, tmp_path: Path) -> None:
        """Test error when input_path option is not a str."""
        plugin = ParquetScanPlugin({'input_path': 123}, tmp_path)

        result = plugin.execute()

        assert isinstance(result, Failure)
        assert isinstance(result.failure(), TypeError)
        assert str(result.failure()) == "Option 'input_path' must be str"

    def test_dry_run_input_path_not_str(self, tmp_path: Path) -> None:
        """Test dry_run error when input_path option is not a str."""
        plugin = ParquetScanPlugin({'input_path': 123}, tmp_path)

        result = plugin.dry_run()

        assert isinstance(result, Failure)
        assert isinstance(result.failure(), TypeError)
        assert str(result.failure()) == "Option 'input_path' must be str"

    def test_map_column_is_read_as_map(self, tmp_path: Path) -> None:
        """Test that a map column keeps the polars 2 Map dtype in both dry_run and execute."""
        parquet_path = tmp_path / 'input.parquet'
        map_dtype = pl.Map(pl.String, pl.Int64)
        attributes = pl.Series('attributes', [{'x': 10, 'y': 20}, {'z': 30}], dtype=map_dtype)
        pl.DataFrame({'id': [1, 2], 'attributes': attributes}).write_parquet(parquet_path)
        plugin = ParquetScanPlugin({'input_path': str(parquet_path)}, tmp_path)

        schema = plugin.dry_run().unwrap()
        collected = plugin.execute().unwrap().lazy().collect()

        assert schema['attributes'] == map_dtype
        assert collected.schema['attributes'] == map_dtype
        assert collected['attributes'].to_list() == [{'x': 10, 'y': 20}, {'z': 30}]

    def test_enum_and_map_written_by_other_tools(self, tmp_path: Path) -> None:
        """Test the dtypes of Parquet ENUM and MAP columns written without polars metadata.

        The fixture was written by DuckDB 1.5.5 with the following statement:

            COPY (SELECT * FROM (VALUES
                (1, 'a'::ENUM('a','b'), MAP {'x': 10, 'y': 20}),
                (2, 'b'::ENUM('a','b'), MAP {'z': 30})
            ) t(id, category, attributes)) TO 'duckdb_enum_map.parquet' (FORMAT parquet);
        """
        plugin = ParquetScanPlugin({'input_path': str(FIXTURES_DIR / 'duckdb_enum_map.parquet')}, tmp_path)

        schema = plugin.dry_run().unwrap()
        collected = plugin.execute().unwrap().lazy().collect()

        assert schema['category'] == pl.String()
        assert schema['attributes'] == pl.Map(pl.String, pl.Int32)
        assert dict(collected.schema) == schema
        assert collected['category'].to_list() == ['a', 'b']
        assert collected['attributes'].to_list() == [{'x': 10, 'y': 20}, {'z': 30}]
