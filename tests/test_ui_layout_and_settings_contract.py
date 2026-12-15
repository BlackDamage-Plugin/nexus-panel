"""Offline UI layout, preference-default, and logging-contract tests."""
from __future__ import annotations

import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
UI_DIR = ROOT / "Sadece Çeviri"
SOURCE_FILES = (
    UI_DIR / "ng_styles.py",
    UI_DIR / "pages" / "theme.py",
    UI_DIR / "ng_app.py",
    UI_DIR / "pages" / "translate.py",
    UI_DIR / "pages" / "settings.py",
    UI_DIR / "pages" / "dashboard.py",
    UI_DIR / "pages" / "about.py",
)
CONFIG_FILE = UI_DIR / "ng_config.py"

# Locked defaults from ng_config.load_prefs before this UI reorganization.
# This deliberately catches accidental deletion or renaming of a public pref.
EXPECTED_PREF_KEYS = {
    "ai_model", "ai_provider", "allow_openrouter_preparation", "source_lang",
    "target_lang", "target_language_code", "batch_size", "max_byte_batch",
    "only_english", "hentai_glossary", "qa_rescue_pass", "qa_rescue_signs",
    "fail_safe_translation", "hstream_mode", "rescue_pass", "translate_song_lyrics",
    "ignore_song_style_for_romaji", "line_merge_mode", "max_retries",
    "account_rpm_limit", "batch_delay_seconds", "content_type", "write_language_header",
    "check_timing_overlaps", "validate_cps_cpl", "collapse_animation_frames",
    "use_fandom_glossary", "generate_html_report", "use_episode_context", "nsfw_mode",
    "protect_positioning", "romaji_block", "skip_romaji_mode",
    "use_style_suffix_detection", "use_song_lyrics_pass", "use_karaoke_collapse",
    "force_no_style", "content_detect", "cps_shorten", "max_line_length",
    "force_translate", "natural_dialogue", "translate", "clean_sub", "smart_merge",
    "simple_mode", "sub_format", "per_file_delay", "ui_theme", "ui_sound", "delay",
    "delay_sn", "media_title", "manual_media_type", "episode", "season",
}

REQUIRED_SETTING_KEYS = {
    "natural_dialogue", "only_english", "nsfw_mode", "force_translate",
    "line_merge_mode", "use_song_lyrics_pass", "translate_song_lyrics",
    "protect_positioning", "collapse_animation_frames", "romaji_block",
    "use_style_suffix_detection", "content_type", "content_detect",
    "use_fandom_glossary", "use_episode_context", "hentai_glossary",
    "max_byte_batch", "batch_delay_seconds", "delay_sn", "account_rpm_limit",
    "max_retries", "qa_rescue_pass", "qa_rescue_signs", "rescue_pass",
    "generate_html_report", "validate_cps_cpl", "check_timing_overlaps",
    "write_language_header", "fail_safe_translation", "ui_sound", "ui_theme",
}


def _parse(path):
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _prefs_default_keys():
    tree = _parse(CONFIG_FILE)
    load_prefs = next(node for node in tree.body
                      if isinstance(node, ast.FunctionDef) and node.name == "load_prefs")
    assignment = next(node for node in ast.walk(load_prefs)
                      if isinstance(node, ast.Assign)
                      and any(isinstance(target, ast.Name) and target.id == "defaults"
                              for target in node.targets)
                      and isinstance(node.value, ast.Dict))
    return {key.value for key in assignment.value.keys if isinstance(key, ast.Constant)}


def _settings_toggle_keys():
    tree = _parse(UI_DIR / "pages" / "settings.py")
    assignment = next(node for node in tree.body
                      if isinstance(node, ast.Assign)
                      and any(isinstance(target, ast.Name) and target.id == "SETTINGS_TOGGLE_KEYS"
                              for target in node.targets))
    return {item.value for item in assignment.value.elts if isinstance(item, ast.Constant)}


class PythonSourceContractTests(unittest.TestCase):
    def test_styles_file_ast_parses(self):
        _parse(SOURCE_FILES[0])

    def test_theme_page_ast_parses(self):
        _parse(SOURCE_FILES[1])

    def test_app_ast_parses(self):
        _parse(SOURCE_FILES[2])

    def test_translate_page_ast_parses(self):
        _parse(SOURCE_FILES[3])

    def test_settings_page_ast_parses(self):
        _parse(SOURCE_FILES[4])

    def test_config_ast_parses(self):
        _parse(CONFIG_FILE)

    def test_all_eight_sources_have_valid_python_ast(self):
        for path in (*SOURCE_FILES, CONFIG_FILE):
            with self.subTest(path=path.name):
                self.assertIsInstance(_parse(path), ast.Module)


class PreferenceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config_keys = _prefs_default_keys()
        cls.settings_source = (UI_DIR / "pages" / "settings.py").read_text(encoding="utf-8")
        cls.toggle_keys = _settings_toggle_keys()

    def test_settings_toggle_keys_all_have_config_defaults(self):
        self.assertTrue(self.toggle_keys)
        self.assertFalse(self.toggle_keys - self.config_keys)

    def test_every_requested_setting_has_config_default(self):
        self.assertFalse(REQUIRED_SETTING_KEYS - self.config_keys)

    def test_all_preexisting_config_defaults_are_preserved(self):
        self.assertFalse(EXPECTED_PREF_KEYS - self.config_keys)

    def test_config_default_snapshot_has_no_unexpected_loss(self):
        self.assertGreaterEqual(len(self.config_keys), len(EXPECTED_PREF_KEYS))

    def test_sound_and_theme_controls_match_config_default_values(self):
        tree = _parse(CONFIG_FILE)
        load_prefs = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "load_prefs")
        defaults = next(node.value for node in ast.walk(load_prefs)
                        if isinstance(node, ast.Assign)
                        and any(isinstance(target, ast.Name) and target.id == "defaults" for target in node.targets)
                        and isinstance(node.value, ast.Dict))
        values = {key.value: value.value for key, value in zip(defaults.keys, defaults.values)
                  if isinstance(key, ast.Constant) and isinstance(value, ast.Constant)}
        self.assertEqual(values["ui_theme"], "nexus")
        self.assertIs(values["ui_sound"], True)
        settings = (UI_DIR / "pages" / "settings.py").read_text(encoding="utf-8")
        self.assertIn('prefs.get("ui_theme", "nexus")', settings)
        self.assertIn('prefs.get("ui_sound", True)', settings)

    def test_sound_preference_is_present_in_settings(self):
        self.assertIn("ui_sound", self.settings_source)
        self.assertIn("_save_ui_sound", self.settings_source)

    def test_theme_preference_is_present_in_settings(self):
        self.assertIn("ui_theme", self.settings_source)
        self.assertIn("save_theme", self.settings_source)

    def test_line_merge_mode_is_still_persisted(self):
        self.assertIn('"line_merge_mode"', self.settings_source)

    def test_content_type_is_still_persisted(self):
        self.assertIn('"content_type"', self.settings_source)

    def test_romaji_pref_keeps_legacy_runtime_mirror(self):
        self.assertIn('current["skip_romaji_mode"] = bool(value)', self.settings_source)

    def test_every_settings_card_heading_is_declared(self):
        for title in ("Genel & Çeviri", "ASS, Vektör & Şarkı", "Sözlük & Wiki", "Performans & Arayüz"):
            with self.subTest(title=title):
                self.assertIn(title, self.settings_source)

    def test_each_required_pref_is_referenced_by_settings_ui(self):
        for key in REQUIRED_SETTING_KEYS:
            with self.subTest(key=key):
                self.assertIn(key, self.settings_source)

    def test_complex_effect_preference_is_exposed(self):
        self.assertIn("clean_complex_effects", self.config_keys)
        self.assertIn("clean_complex_effects", self.settings_source)


class TranslationLoggingContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (UI_DIR / "pages" / "translate.py").read_text(encoding="utf-8")

    def test_terminal_lines_state_key_is_kept(self):
        self.assertIn('state.setdefault("terminal_lines", [])', self.source)

    def test_log_lines_state_key_is_kept(self):
        self.assertIn('state.setdefault("log_lines", [])', self.source)

    def test_terminal_lines_clear_contract_is_kept(self):
        self.assertIn('state["terminal_lines"] = []', self.source)

    def test_log_lines_clear_contract_is_kept(self):
        self.assertIn('state["log_lines"] = []', self.source)

    def test_terminal_buffer_remains_capped_at_five_thousand(self):
        self.assertIn("if len(tl) > 5000", self.source)
        self.assertIn("tl[:len(tl)-5000]", self.source)

    def test_initial_terminal_restores_five_thousand_lines(self):
        self.assertIn("_existing[-5000:]", self.source)

    def test_live_terminal_label_promises_five_thousand_lines(self):
        self.assertIn("son 5.000 satır", self.source)

    def test_diagnostic_display_redaction_is_still_used(self):
        self.assertIn("_worker_output_for_display", self.source)
        self.assertIn("public_page_status_line", self.source)

    def test_public_log_buffer_retains_eight_hundred_line_bound(self):
        self.assertIn("if len(ll) > 800", self.source)

    def test_three_step_translation_flow_is_labeled(self):
        for phrase in ("Dosya Seç", "Ayarlar &amp; Model", "Çeviri &amp; İzleme"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.source)

    def test_media_identity_preview_contains_episode_and_wiki_evidence(self):
        for phrase in ("Medya kimliği önizlemesi", "Sezon:", "Bölüm:", "Wiki kanıtı:"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.source)


class NavigationAndDesignContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_source = (UI_DIR / "ng_app.py").read_text(encoding="utf-8")
        cls.style_source = (UI_DIR / "ng_styles.py").read_text(encoding="utf-8")
        cls.theme_source = (UI_DIR / "pages" / "theme.py").read_text(encoding="utf-8")

    def test_sidebar_groups_include_information_and_quality(self):
        self.assertIn("BİLGİ & KALİTE", self.app_source)

    def test_sidebar_groups_include_connections(self):
        self.assertIn("BAĞLANTILAR", self.app_source)

    def test_sidebar_groups_include_system(self):
        self.assertIn("SİSTEM", self.app_source)

    def test_flat_nav_route_list_is_derived_from_groups(self):
        self.assertIn("NAV = [item for _group, items in NAV_GROUPS for item in items]", self.app_source)

    def test_every_navigation_route_has_a_page_builder(self):
        tree = _parse(UI_DIR / "ng_app.py")
        nav_groups = next(node for node in tree.body if isinstance(node, ast.Assign)
                          and any(isinstance(t, ast.Name) and t.id == "NAV_GROUPS" for t in node.targets))
        nav_keys = {entry.elts[0].value for group in nav_groups.value.elts
                    for entry in group.elts[1].elts}
        builders = next(node for node in tree.body if isinstance(node, ast.Assign)
                        and any(isinstance(t, ast.Name) and t.id == "PAGE_BUILDERS" for t in node.targets))
        builder_keys = {key.value for key in builders.value.keys if isinstance(key, ast.Constant)}
        self.assertEqual(nav_keys, builder_keys)

    def test_shared_spacing_tokens_exist(self):
        self.assertIn("--nx-space-4", self.style_source)

    def test_shared_step_hierarchy_styles_exist(self):
        self.assertIn(".nx-step-heading", self.style_source)
        self.assertIn(".nx-step-number", self.style_source)

    def test_common_settings_grid_and_responsive_rules_exist(self):
        self.assertIn(".nx-settings-grid", self.style_source)
        self.assertIn("@media (max-width:900px)", self.style_source)

    def test_theme_page_uses_shared_layout_class(self):
        self.assertIn('classes("nx-page nx-theme-page")', self.theme_source)

    def test_primary_and_secondary_button_sizes_remain_consistent(self):
        self.assertIn(".nx-btn-sm", self.style_source)
        self.assertIn(".nx-btn-lg", self.style_source)

    def test_shared_token_contract_is_declared(self):
        for token in ("--nx-bg", "--nx-surface", "--nx-elevated", "--nx-border", "--nx-text",
                      "--nx-muted", "--nx-accent", "--nx-success", "--nx-warn", "--nx-danger",
                      "--nx-radius", "--nx-radius-sm"):
            with self.subTest(token=token):
                self.assertIn(token, self.style_source)

    def test_shared_layout_contract_classes_are_declared(self):
        for class_name in (".nx-page", ".nx-page-header", ".nx-page-title", ".nx-page-sub",
                           ".nx-grid-2", ".nx-grid-3", ".nx-grid-workspace", ".nx-card",
                           ".nx-card-header", ".nx-card-title", ".nx-card-desc"):
            with self.subTest(class_name=class_name):
                self.assertIn(class_name, self.style_source)

    def test_badge_state_classes_are_declared(self):
        for class_name in (".nx-badge.is-ok", ".nx-badge.is-warn", ".nx-badge.is-err", ".nx-badge.is-info"):
            with self.subTest(class_name=class_name):
                self.assertIn(class_name, self.style_source)

    def test_studio_steps_sticky_bar_and_terminal_classes_are_declared(self):
        for class_name in (".nx-step-bar", ".nx-step-pill", ".nx-sticky-bar", ".nx-terminal-shell"):
            with self.subTest(class_name=class_name):
                self.assertIn(class_name, self.style_source)

    def test_translation_inline_style_calls_are_under_budget(self):
        tree = _parse(UI_DIR / "pages" / "translate.py")
        style_calls = [node for node in ast.walk(tree)
                       if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                       and node.func.attr == "style"]
        self.assertLess(len(style_calls), 35)

    def test_translation_has_no_inline_style_calls_left(self):
        tree = _parse(UI_DIR / "pages" / "translate.py")
        style_calls = [node for node in ast.walk(tree)
                       if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                       and node.func.attr == "style"]
        self.assertEqual([], [c.lineno for c in style_calls])

    def test_no_inline_nx_hash_classes_are_referenced(self):
        for path in SOURCE_FILES:
            source = path.read_text(encoding="utf-8")
            with self.subTest(file=path.name):
                self.assertNotIn("nx-inline-", source)

    def test_app_shell_has_no_inline_style_or_style_attributes(self):
        source = (UI_DIR / "ng_app.py").read_text(encoding="utf-8")
        self.assertNotIn(".style(", source)
        self.assertNotIn("style=", source)

    def test_settings_page_has_no_inline_style_attributes(self):
        source = (UI_DIR / "pages" / "settings.py").read_text(encoding="utf-8")
        self.assertNotIn(".style(", source)
        self.assertNotIn("style=", source)

    def test_every_referenced_nx_class_is_declared_in_stylesheet(self):
        import re
        css = (UI_DIR / "ng_styles.py").read_text(encoding="utf-8")
        defined = set(re.findall(r"\.(nx-[a-z0-9-]+)", css))
        checked = (
            UI_DIR / "ng_app.py",
            UI_DIR / "pages" / "theme.py",
            UI_DIR / "pages" / "translate.py",
            UI_DIR / "pages" / "settings.py",
            UI_DIR / "pages" / "dashboard.py",
            UI_DIR / "pages" / "about.py",
        )
        for path in checked:
            source = path.read_text(encoding="utf-8")
            for match in re.finditer(r'classes\(([^)]*)\)', source):
                for literal in re.findall(r'["\']([^"\']*)["\']', match.group(1)):
                    for token in literal.replace("{", " ").replace("}", " ").split():
                        if not token.startswith("nx-"):
                            continue
                        with self.subTest(file=path.name, cls=token):
                            self.assertIn(token, defined)

    def test_translation_uses_two_column_studio_layout(self):
        source = (UI_DIR / "pages" / "translate.py").read_text(encoding="utf-8")
        self.assertIn('classes("nx-grid-workspace")', source)
        self.assertIn('classes("nx-workspace-main")', source)
        self.assertIn('classes("nx-workspace-monitor")', source)

    def test_provider_expert_settings_start_collapsed(self):
        source = (UI_DIR / "pages" / "translate.py").read_text(encoding="utf-8")
        self.assertIn('ui.expansion("Gelişmiş Çeviri Seçenekleri", icon="tune")', source)
        self.assertIn('ui.expansion("Sağlayıcı ayarları", icon="tune")', source)

    def test_terminal_has_clear_copy_and_scroll_controls(self):
        source = (UI_DIR / "pages" / "translate.py").read_text(encoding="utf-8")
        for control in ("Temizle", "Kopyala", "En alta in", "nx-autoscroll-btn"):
            with self.subTest(control=control):
                self.assertIn(control, source)

    def test_settings_page_uses_four_tabs(self):
        source = (UI_DIR / "pages" / "settings.py").read_text(encoding="utf-8")
        self.assertEqual(source.count("ui.tab(\""), 4)
        self.assertIn('ui.expansion("Gelişmiş Bağlantı & Sistem Promptu"', source)

    def test_dashboard_contains_one_prominent_start_action(self):
        tree = _parse(UI_DIR / "pages" / "dashboard.py")
        buttons = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                   and isinstance(node.func, ast.Attribute) and node.func.attr == "button"]
        self.assertEqual(len(buttons), 1)
        self.assertIn("Yeni Çeviri Başlat", (UI_DIR / "pages" / "dashboard.py").read_text(encoding="utf-8"))

    def test_dashboard_has_three_summary_cards_and_three_step_guide(self):
        source = (UI_DIR / "pages" / "dashboard.py").read_text(encoding="utf-8")
        self.assertEqual(source.count("_summary_card("), 4)  # declaration + three cards
        self.assertIn("3 Adımda Çeviri", source)
        self.assertIn("Dosya veya klasör seç", source)

    def test_dashboard_and_about_use_shared_page_shell(self):
        for page in ("dashboard.py", "about.py"):
            source = (UI_DIR / "pages" / page).read_text(encoding="utf-8")
            with self.subTest(page=page):
                self.assertIn('classes("nx-page', source)
                self.assertIn('classes("nx-card', source)

    def test_sidebar_is_230px_and_has_bottom_version_label(self):
        self.assertIn("width:230px;min-width:230px", self.style_source)
        self.assertIn("nx-sidebar-version", self.app_source)


if __name__ == "__main__":
    unittest.main()
