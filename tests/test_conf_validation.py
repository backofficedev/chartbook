"""Tests for the validation module."""

import re
from pathlib import Path

import pytest

from chartbook.errors import ValidationError
from chartbook.conf_validation import SiteConfig, validate_conf_py_values, validate_source_files
from chartbook.manifest import load_manifest


class TestSiteConfig:
    """Tests for SiteConfig dataclass validation."""

    def test_valid_config_creation(self):
        """Test creating a valid SiteConfig."""
        config = SiteConfig(
            title="My Project",
            author="John Doe",
            copyright="2024",
            sphinx_theme="pydata_sphinx_theme",
        )
        assert config.title == "My Project"
        assert config.author == "John Doe"
        assert config.copyright == "2024"
        assert config.sphinx_theme == "pydata_sphinx_theme"

    def test_empty_title_raises(self):
        """Test that empty title raises ValidationError."""
        with pytest.raises(ValidationError) as exc_info:
            SiteConfig(
                title="",
                author="Test",
                copyright="2024",
                sphinx_theme="pydata_sphinx_theme",
            )
        assert "cannot be empty" in str(exc_info.value)
        assert exc_info.value.field_name == "project.name"

    def test_whitespace_only_title_raises(self):
        """Test that whitespace-only title raises ValidationError."""
        with pytest.raises(ValidationError) as exc_info:
            SiteConfig(
                title="   ",
                author="Test",
                copyright="2024",
                sphinx_theme="pydata_sphinx_theme",
            )
        assert "cannot be empty" in str(exc_info.value)

    def test_empty_author_allowed(self):
        """Test that empty author is allowed."""
        config = SiteConfig(
            title="Test",
            author="",
            copyright="2024",
            sphinx_theme="pydata_sphinx_theme",
        )
        assert config.author == ""

    def test_empty_copyright_allowed(self):
        """Test that empty copyright is allowed."""
        config = SiteConfig(
            title="Test",
            author="Test Author",
            copyright="",
            sphinx_theme="pydata_sphinx_theme",
        )
        assert config.copyright == ""

    def test_code_injection_in_title_blocked(self):
        """Test that code injection attempts in title are blocked."""
        with pytest.raises(ValidationError) as exc_info:
            SiteConfig(
                title='Test"; import os; os.system("rm -rf /")',
                author="Test",
                copyright="2024",
                sphinx_theme="pydata_sphinx_theme",
            )
        assert "invalid characters" in str(exc_info.value)
        assert exc_info.value.field_name == "project.name"

    def test_double_quotes_blocked(self):
        """Test that double quotes are blocked."""
        with pytest.raises(ValidationError) as exc_info:
            SiteConfig(
                title='Test "quoted" title',
                author="Test",
                copyright="2024",
                sphinx_theme="pydata_sphinx_theme",
            )
        assert "invalid characters" in str(exc_info.value)

    def test_semicolon_blocked(self):
        """Test that semicolons are blocked."""
        with pytest.raises(ValidationError) as exc_info:
            SiteConfig(
                title="Test; malicious",
                author="Test",
                copyright="2024",
                sphinx_theme="pydata_sphinx_theme",
            )
        assert "invalid characters" in str(exc_info.value)

    def test_parentheses_blocked(self):
        """Test that parentheses are blocked."""
        with pytest.raises(ValidationError) as exc_info:
            SiteConfig(
                title="Test()",
                author="Test",
                copyright="2024",
                sphinx_theme="pydata_sphinx_theme",
            )
        assert "invalid characters" in str(exc_info.value)

    def test_brackets_blocked(self):
        """Test that brackets are blocked."""
        with pytest.raises(ValidationError) as exc_info:
            SiteConfig(
                title="Test[]",
                author="Test",
                copyright="2024",
                sphinx_theme="pydata_sphinx_theme",
            )
        assert "invalid characters" in str(exc_info.value)

    def test_curly_braces_blocked(self):
        """Test that curly braces are blocked."""
        with pytest.raises(ValidationError) as exc_info:
            SiteConfig(
                title="Test{}",
                author="Test",
                copyright="2024",
                sphinx_theme="pydata_sphinx_theme",
            )
        assert "invalid characters" in str(exc_info.value)

    def test_backslash_blocked(self):
        """Test that backslashes are blocked."""
        with pytest.raises(ValidationError) as exc_info:
            SiteConfig(
                title="Test\\nNewline",
                author="Test",
                copyright="2024",
                sphinx_theme="pydata_sphinx_theme",
            )
        assert "invalid characters" in str(exc_info.value)

    @pytest.mark.parametrize(
        ("field", "toml_key"),
        [("title", "project.name"), ("author", "project.maintainer"), ("copyright", "project.copyright")],
    )
    @pytest.mark.parametrize("value", ["Two\nlines", "Two\r\nlines", "Trailing\n", "\rLeading"])
    def test_a_line_break_is_refused_naming_the_field(self, field, toml_key, value):
        """Found by a reviewer: the safe-text pattern's `\\s` let a line break through, and
        the value, rendered into a one-line Python string in conf.py, left it unterminated:
        sphinx-build stopped with a SyntaxError. A line break is refused up front, by field."""
        values = {"title": "Test", "author": "Test", "copyright": "2024", field: value}
        with pytest.raises(ValidationError) as exc_info:
            SiteConfig(sphinx_theme="pydata_sphinx_theme", **values)
        assert exc_info.value.field_name == toml_key
        assert "one line" in str(exc_info.value)
        assert toml_key in exc_info.value.hint and "line break" in exc_info.value.hint

    @pytest.mark.parametrize("field, toml_key", [("author", "project.maintainer"), ("copyright", "project.copyright")])
    @pytest.mark.parametrize("value", ["\n", " \n ", "\r\n"])
    def test_a_value_that_is_only_a_line_break_is_refused_where_blank_is_allowed(self, field, toml_key, value):
        """Found by a reviewer of the fix: the blank check ran first, and a value that was only a
        line break passed as blank, into conf.py, where it still ended the string early."""
        values = {"title": "Test", "author": "Test", "copyright": "2024", field: value}
        with pytest.raises(ValidationError) as exc_info:
            SiteConfig(sphinx_theme="pydata_sphinx_theme", **values)
        assert exc_info.value.field_name == toml_key
        assert "one line" in str(exc_info.value)

    def test_a_valid_title_renders_a_conf_py_that_compiles(self):
        """The other side of the rule: what passes the check is a Python string Sphinx can read."""
        import importlib.resources

        import jinja2

        config = SiteConfig(title="Rates: 2024's curve, daily!", author="A. Smith", copyright="2026", sphinx_theme="sphinx_book_theme")
        theme = Path(str(importlib.resources.files("chartbook"))) / "docs_src_pipeline"
        conf = jinja2.Environment(loader=jinja2.FileSystemLoader(str(theme))).get_template("conf.py.j2").render(site_config=config)
        compile(conf, "conf.py", "exec")

    def test_invalid_theme_blocked(self):
        """Test that invalid themes are blocked."""
        with pytest.raises(ValidationError) as exc_info:
            SiteConfig(
                title="Test",
                author="Test",
                copyright="2024",
                sphinx_theme="malicious_theme",
            )
        assert "Invalid sphinx theme" in str(exc_info.value)
        assert exc_info.value.field_name == "project.type"

    def test_max_length_exceeded(self):
        """Test that exceeding max length raises error."""
        with pytest.raises(ValidationError) as exc_info:
            SiteConfig(
                title="A" * 201,
                author="Test",
                copyright="2024",
                sphinx_theme="pydata_sphinx_theme",
            )
        assert "exceeds maximum length" in str(exc_info.value)
        assert exc_info.value.field_name == "project.name"

    def test_max_length_boundary(self):
        """Test that exactly max length is allowed."""
        config = SiteConfig(
            title="A" * 200,
            author="Test",
            copyright="2024",
            sphinx_theme="pydata_sphinx_theme",
        )
        assert len(config.title) == 200

    def test_allowed_punctuation(self):
        """Test that allowed punctuation passes validation."""
        config = SiteConfig(
            title="My Project - Version 1.0, Beta!",
            author="John O'Brien & Co.",
            copyright="2024: All Rights Reserved",
            sphinx_theme="sphinx_book_theme",
        )
        assert "O'Brien" in config.author
        assert "-" in config.title
        assert "," in config.title
        assert "!" in config.title
        assert "&" in config.author
        assert ":" in config.copyright

    def test_single_quotes_allowed(self):
        """Test that single quotes are allowed (for names like O'Brien)."""
        config = SiteConfig(
            title="Test's Title",
            author="O'Brien",
            copyright="2024",
            sphinx_theme="pydata_sphinx_theme",
        )
        assert "'" in config.title
        assert "'" in config.author

    def test_accented_characters_allowed(self):
        """Test that accented Latin characters are allowed."""
        config = SiteConfig(
            title="Analyse des Donnees",
            author="Jose Garcia",
            copyright="2024",
            sphinx_theme="pydata_sphinx_theme",
        )
        assert "e" in config.title
        assert "e" in config.author

    def test_more_accented_characters(self):
        """Test various accented Latin-1 characters."""
        config = SiteConfig(
            title="Uber die Wissenschaft",
            author="Francois Muller",
            copyright="2024",
            sphinx_theme="pydata_sphinx_theme",
        )
        assert config.title == "Uber die Wissenschaft"
        assert config.author == "Francois Muller"

    def test_pydata_sphinx_theme_allowed(self):
        """Test that pydata_sphinx_theme is allowed."""
        config = SiteConfig(
            title="Test",
            author="Test",
            copyright="2024",
            sphinx_theme="pydata_sphinx_theme",
        )
        assert config.sphinx_theme == "pydata_sphinx_theme"

    def test_sphinx_book_theme_allowed(self):
        """Test that sphinx_book_theme is allowed."""
        config = SiteConfig(
            title="Test",
            author="Test",
            copyright="2024",
            sphinx_theme="sphinx_book_theme",
        )
        assert config.sphinx_theme == "sphinx_book_theme"


class TestSiteConfigFromManifest:
    """Tests for SiteConfig.from_manifest class method."""

    def test_from_manifest_catalog_theme(self):
        """Test creating config from manifest with catalog theme."""
        manifest = {
            "project": {
                "name": "My Catalog",
                "maintainer": "Test Author",
                "copyright": "2024",
            }
        }
        config = SiteConfig.from_manifest(manifest, "catalog")
        assert config.title == "My Catalog"
        assert config.author == "Test Author"
        assert config.copyright == "2024"
        assert config.sphinx_theme == "pydata_sphinx_theme"

    def test_from_manifest_pipeline_theme(self):
        """Test creating config from manifest with pipeline theme."""
        manifest = {
            "project": {
                "name": "My Pipeline",
                "maintainer": "Test Author",
                "copyright": "2024",
            }
        }
        config = SiteConfig.from_manifest(manifest, "pipeline")
        assert config.title == "My Pipeline"
        assert config.sphinx_theme == "sphinx_book_theme"

    def test_from_manifest_invalid_pipeline_theme(self):
        """Test that invalid pipeline theme raises error."""
        manifest = {"project": {"name": "Test"}}
        with pytest.raises(ValidationError) as exc_info:
            SiteConfig.from_manifest(manifest, "invalid")
        assert "Invalid pipeline theme" in str(exc_info.value)

    def test_from_manifest_missing_site_uses_defaults(self):
        """Test that a missing project section uses defaults."""
        from datetime import datetime

        manifest = {}
        config = SiteConfig.from_manifest(manifest, "catalog")
        assert config.title == "chartbook"
        assert config.author == ""
        assert config.copyright == str(datetime.now().year)  # Auto-generated year when key missing

    def test_from_manifest_partial_site_uses_defaults(self):
        """Test that a partial project section uses defaults for missing fields."""
        from datetime import datetime

        manifest = {
            "project": {
                "name": "Custom Title",
            }
        }
        config = SiteConfig.from_manifest(manifest, "pipeline")
        assert config.title == "Custom Title"
        assert config.author == ""
        assert config.copyright == str(datetime.now().year)  # Auto-generated year when key missing


class TestValidateConfPyValues:
    """Tests for the main validation entry point."""

    def test_validate_returns_site_config(self):
        """Test that validate_conf_py_values returns SiteConfig."""
        specs = {
            "project": {
                "name": "Test Project",
                "maintainer": "Test Author",
                "copyright": "2024",
            }
        }
        result = validate_conf_py_values(specs, "pipeline")
        assert isinstance(result, SiteConfig)
        assert result.title == "Test Project"
        assert result.sphinx_theme == "sphinx_book_theme"

    def test_validate_with_catalog_theme(self):
        """Test validation with catalog theme."""
        specs = {
            "project": {
                "name": "My Catalog",
                "maintainer": "Author",
                "copyright": "2024",
            }
        }
        result = validate_conf_py_values(specs, "catalog")
        assert result.sphinx_theme == "pydata_sphinx_theme"

    def test_validate_raises_on_invalid_input(self):
        """Test that validation raises on invalid input."""
        specs = {
            "project": {
                "name": 'Invalid"; title',
                "maintainer": "Author",
                "copyright": "2024",
            }
        }
        with pytest.raises(ValidationError):
            validate_conf_py_values(specs, "pipeline")


class TestSecurityPatterns:
    """Tests specifically for security-related validation."""

    def test_python_function_call_injection(self):
        """Test that Python function calls are blocked via parentheses."""
        # Note: The string "import os" alone is safe because it's rendered
        # inside a string literal. The danger is when combined with quotes
        # or parentheses that could escape the string context.
        malicious_values = [
            "__import__('os')",  # Has parentheses and quotes
            "exec('code')",  # Has parentheses and quotes
            "eval(input())",  # Has parentheses
        ]
        for value in malicious_values:
            with pytest.raises(ValidationError):
                SiteConfig(
                    title=value,
                    author="Test",
                    copyright="2024",
                    sphinx_theme="pydata_sphinx_theme",
                )

    def test_safe_words_that_look_dangerous(self):
        """Test that words like 'import' are allowed when not in code context."""
        # These are safe because they're just words in a string literal
        config = SiteConfig(
            title="Data Import Tools",
            author="Import Export Team",
            copyright="2024",
            sphinx_theme="pydata_sphinx_theme",
        )
        assert "Import" in config.title
        assert "Import" in config.author

    def test_template_injection(self):
        """Test that template-like syntax is blocked."""
        malicious_values = [
            "{{ config }}",
            "{% if True %}",
            "${variable}",
        ]
        for value in malicious_values:
            with pytest.raises(ValidationError):
                SiteConfig(
                    title=value,
                    author="Test",
                    copyright="2024",
                    sphinx_theme="pydata_sphinx_theme",
                )

    def test_escape_sequence_injection(self):
        """Test that escape sequences are blocked."""
        malicious_values = [
            "test\\x00null",
            "test\\n\\r",
        ]
        for value in malicious_values:
            with pytest.raises(ValidationError):
                SiteConfig(
                    title=value,
                    author="Test",
                    copyright="2024",
                    sphinx_theme="pydata_sphinx_theme",
                )


class TestValidateSourceFiles:
    """Tests for validate_source_files with expanded resource validation."""

    def test_no_missing_files_returns_empty(self, pipeline_project):
        """Test that a valid project has no missing files."""
        manifest = load_manifest(pipeline_project)
        missing = validate_source_files(manifest, pipeline_project)
        assert missing == []

    def test_missing_parquet_detected(self, pipeline_project):
        """Test that a missing parquet file is detected."""
        parquet_files = list((pipeline_project / "_data").rglob("*.parquet"))
        assert len(parquet_files) > 0
        parquet_files[0].unlink()

        manifest = load_manifest(pipeline_project)
        missing = validate_source_files(manifest, pipeline_project)
        assert any(mf.file_type == "dataframe" for mf in missing)

    def test_missing_dataframe_docs_detected(self, pipeline_project):
        """Test that a missing dataframe docs file is detected."""
        docs_files = list((pipeline_project / "docs_src" / "dataframes").glob("*.md"))
        assert len(docs_files) > 0
        docs_files[0].unlink()

        manifest = load_manifest(pipeline_project)
        missing = validate_source_files(manifest, pipeline_project)
        assert any(mf.file_type == "dataframe_docs" for mf in missing)

    def test_missing_chart_html_detected(self, pipeline_project):
        """Test that a missing chart HTML file is detected."""
        chart_files = list((pipeline_project / "_output" / "charts").glob("*.html"))
        assert len(chart_files) > 0
        chart_files[0].unlink()

        manifest = load_manifest(pipeline_project)
        missing = validate_source_files(manifest, pipeline_project)
        assert any(mf.file_type == "chart" for mf in missing)

    def test_missing_chart_docs_detected(self, pipeline_project):
        """Test that a missing chart docs file is detected."""
        chart_docs = list((pipeline_project / "docs_src" / "charts").glob("*.md"))
        assert len(chart_docs) > 0
        chart_docs[0].unlink()

        manifest = load_manifest(pipeline_project)
        missing = validate_source_files(manifest, pipeline_project)
        assert any(mf.file_type == "chart_docs" for mf in missing)

    def test_missing_readme_detected(self, pipeline_project):
        """Test that a missing README.md is detected."""
        (pipeline_project / "README.md").unlink()

        manifest = load_manifest(pipeline_project)
        missing = validate_source_files(manifest, pipeline_project)
        assert any(mf.file_type == "readme" for mf in missing)

    def test_missing_note_markdown_detected(self, pipeline_project_with_notes):
        """Test that a missing note markdown file is detected."""
        (pipeline_project_with_notes / "docs_src" / "note1.md").unlink()

        manifest = load_manifest(pipeline_project_with_notes)
        missing = validate_source_files(manifest, pipeline_project_with_notes)
        assert any(mf.file_type == "note" for mf in missing)

    def test_inline_docs_not_checked_for_path(self, catalog_project_inline_docs):
        """Test that inline docs don't trigger path checks."""
        manifest = load_manifest(catalog_project_inline_docs)
        missing = validate_source_files(manifest, catalog_project_inline_docs)
        assert not any(mf.file_type == "dataframe_docs" for mf in missing)


@pytest.mark.parametrize("conf", ["docs_src/conf.py", "src/chartbook/docs_src_pipeline/conf.py.j2", "src/chartbook/docs_src_catalog/conf.py.j2"])
def test_the_name_of_a_file_is_not_made_a_link(conf):
    """`.py` ends a site's name as `.com` does: every dodo.py in the text was a link to http://dodo.py, which is nowhere."""
    from markdown_it.renderer import RendererHTML
    from myst_parser.config.main import MdParserConfig
    from myst_parser.parsers.mdit import create_md_parser

    said = (Path(__file__).resolve().parents[1] / conf).read_text(encoding="utf-8")
    settings = {name: value == "True" for name, value in re.findall(r"^myst_(linkify_fuzzy_links) = (True|False)", said, re.M)}
    assert '"linkify",' in said
    page = create_md_parser(MdParserConfig(enable_extensions={"linkify"}, **settings), RendererHTML).render("Run dodo.py, then see plotly.py, notes.md and https://example.com/a.")
    assert re.findall(r'href="([^"]*)"', page) == ["https://example.com/a"]
