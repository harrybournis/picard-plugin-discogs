"""PyQt6 OptionsPage for configuring Discogs authentication, matching, and tag mappings."""

from __future__ import annotations

from typing import ClassVar

from picard.plugin3.api import OptionsPage, PageOptionConfigs
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from .client import configure_discogs_rate_limit
from .config import (
    DEFAULT_MAPPINGS,
    OPT_ENABLE_SEARCH,
    OPT_EXPOSE_SCRIPT_VARS,
    OPT_MAPPINGS,
    OPT_MIN_SEARCH_SCORE,
    OPT_USE_ANV,
    OPT_USE_MB_URLS,
    SOURCE_PRESETS,
    MappingRule,
    PluginConfig,
    Scope,
    WriteMode,
)


class DiscogsOptionsPage(OptionsPage):
    """Plugin settings page under Options -> Plugins -> Discogs."""

    NAME = "discogs"
    TITLE = "Discogs"
    PARENT = "plugins"

    OPTIONS: ClassVar[PageOptionConfigs] = {
        OPT_USE_MB_URLS: {"widgets": ["use_mb_urls_cb"], "restore": True},
        OPT_ENABLE_SEARCH: {"widgets": ["enable_search_cb"], "restore": True},
        OPT_MIN_SEARCH_SCORE: {
            "widgets": ["min_search_score_spin", "min_search_score_label"],
            "restore": True,
        },
        OPT_USE_ANV: {"widgets": ["use_anv_cb"], "restore": True},
        OPT_EXPOSE_SCRIPT_VARS: {"widgets": ["expose_script_vars_cb"], "restore": True},
        OPT_MAPPINGS: {"widgets": ["mappings_table"], "restore": True},
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.plugin_config = PluginConfig(self.api)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        # --- Authentication Group ---
        auth_group = QGroupBox(self.api.tr("options.auth.group", "Discogs Authentication"))
        auth_layout = QFormLayout(auth_group)

        self.token_input = QLineEdit()
        self.token_input.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self.token_input.setPlaceholderText(
            self.api.tr("options.auth.placeholder", "Optional Personal Access Token")
        )
        auth_layout.addRow(
            self.api.tr("options.auth.token_label", "Personal Access Token:"),
            self.token_input,
        )

        auth_hint = QLabel(
            self.api.tr(
                "options.auth.hint",
                'Generate a token at <a href="https://www.discogs.com/settings/developers">'
                "discogs.com/settings/developers</a> to increase the rate limit from 25 to "
                "60 requests/minute.",
            )
        )
        auth_hint.setOpenExternalLinks(True)
        auth_hint.setWordWrap(True)
        auth_layout.addRow(auth_hint)
        root.addWidget(auth_group)

        # --- Matching & Formatting Group ---
        match_group = QGroupBox(
            self.api.tr("options.matching.group", "Release Matching & Formatting")
        )
        match_layout = QVBoxLayout(match_group)

        self.use_mb_urls_cb = QCheckBox(
            self.api.tr(
                "options.matching.use_mb_urls",
                "Use Discogs URL relationships from MusicBrainz "
                "(enable 'Use release relationships' in Metadata options)",
            )
        )
        match_layout.addWidget(self.use_mb_urls_cb)

        self.enable_search_cb = QCheckBox(
            self.api.tr(
                "options.matching.enable_search",
                "Fallback to Discogs API search (barcode, catalog number, "
                "artist + album) when no URL exists",
            )
        )
        match_layout.addWidget(self.enable_search_cb)

        score_row = QHBoxLayout()
        self.min_search_score_label = QLabel(
            self.api.tr("options.matching.min_score", "Minimum search match confidence:")
        )
        self.min_search_score_spin = QDoubleSpinBox()
        self.min_search_score_spin.setRange(0.0, 1.0)
        self.min_search_score_spin.setSingleStep(0.05)
        self.min_search_score_spin.setDecimals(2)
        score_row.addWidget(self.min_search_score_label)
        score_row.addWidget(self.min_search_score_spin)
        score_row.addStretch(1)
        match_layout.addLayout(score_row)

        self.use_anv_cb = QCheckBox(
            self.api.tr(
                "options.matching.use_anv",
                "Prefer Discogs Artist Name Variation (ANV) as printed on release "
                "over canonical artist name",
            )
        )
        match_layout.addWidget(self.use_anv_cb)

        self.expose_script_vars_cb = QCheckBox(
            self.api.tr(
                "options.matching.expose_vars",
                "Expose %_discogs_*% hidden variables for Tagger Scripts",
            )
        )
        match_layout.addWidget(self.expose_script_vars_cb)
        root.addWidget(match_group)

        # --- Mapping Table Group ---
        map_group = QGroupBox(
            self.api.tr("options.mappings.group", "Metadata Field & Credit Role Mappings")
        )
        map_layout = QVBoxLayout(map_group)

        map_help = QLabel(
            self.api.tr(
                "options.mappings.help",
                "Map Discogs credit roles (e.g. role:Producer, Co-producer), company roles "
                "(e.g. companies:Mastered At), identifiers (e.g. identifiers:Barcode), or JSON "
                "dot-paths (e.g. styles, labels.catno, notes) to Picard tag names.",
            )
        )
        map_help.setWordWrap(True)
        map_layout.addWidget(map_help)

        self.mappings_table = QTableWidget(0, 5)
        self.mappings_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.mappings_table.setHorizontalHeaderLabels(
            [
                self.api.tr("options.mappings.col.enabled", "On"),
                self.api.tr("options.mappings.col.source", "Discogs Source"),
                self.api.tr("options.mappings.col.target", "Picard Tag"),
                self.api.tr("options.mappings.col.scope", "Scope"),
                self.api.tr("options.mappings.col.mode", "Write Mode"),
            ]
        )
        header = self.mappings_table.horizontalHeader()
        if header is not None:
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        map_layout.addWidget(self.mappings_table, stretch=1)

        btn_row = QHBoxLayout()
        self.add_row_btn = QPushButton(self.api.tr("options.mappings.add", "Add Mapping"))
        self.remove_row_btn = QPushButton(self.api.tr("options.mappings.remove", "Remove Selected"))
        self.reset_rows_btn = QPushButton(
            self.api.tr("options.mappings.reset", "Reset Default Mappings")
        )
        self.add_row_btn.clicked.connect(self._on_add_row)
        self.remove_row_btn.clicked.connect(self._on_remove_selected_rows)
        self.reset_rows_btn.clicked.connect(self._on_reset_default_rows)

        btn_row.addWidget(self.add_row_btn)
        btn_row.addWidget(self.remove_row_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.reset_rows_btn)
        map_layout.addLayout(btn_row)

        root.addWidget(map_group, stretch=1)

    def _append_rule_row(self, rule: MappingRule) -> None:
        row = self.mappings_table.rowCount()
        self.mappings_table.insertRow(row)

        # Column 0: Centered checkbox
        cb_container = QWidget()
        cb_layout = QHBoxLayout(cb_container)
        cb_layout.setContentsMargins(4, 0, 4, 0)
        cb_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        enabled_cb = QCheckBox()
        enabled_cb.setChecked(rule.enabled)
        cb_layout.addWidget(enabled_cb)
        self.mappings_table.setCellWidget(row, 0, cb_container)

        # Column 1: Editable Source ComboBox
        source_combo = QComboBox()
        source_combo.setEditable(True)
        source_combo.addItems(SOURCE_PRESETS)
        source_combo.setCurrentText(rule.source)
        self.mappings_table.setCellWidget(row, 1, source_combo)

        # Column 2: Target Picard Tag LineEdit
        target_edit = QLineEdit(rule.target)
        target_edit.setPlaceholderText("e.g. producer")
        self.mappings_table.setCellWidget(row, 2, target_edit)

        # Column 3: Scope ComboBox
        scope_combo = QComboBox()
        scope_items = (
            (Scope.TRACK, self.api.tr("options.scope.track", "Track")),
            (Scope.ALBUM, self.api.tr("options.scope.album", "Album")),
            (Scope.BOTH, self.api.tr("options.scope.both", "Both")),
        )
        for idx, (sc, label) in enumerate(scope_items):
            scope_combo.addItem(label, sc.value)
            if sc == rule.scope:
                scope_combo.setCurrentIndex(idx)
        self.mappings_table.setCellWidget(row, 3, scope_combo)

        # Column 4: WriteMode ComboBox
        mode_combo = QComboBox()
        mode_items = (
            (WriteMode.APPEND, self.api.tr("options.mode.append", "Append Unique")),
            (WriteMode.IF_EMPTY, self.api.tr("options.mode.if_empty", "Only If Empty")),
            (WriteMode.OVERWRITE, self.api.tr("options.mode.overwrite", "Overwrite")),
        )
        for idx, (wm, label) in enumerate(mode_items):
            mode_combo.addItem(label, wm.value)
            if wm == rule.mode:
                mode_combo.setCurrentIndex(idx)
        self.mappings_table.setCellWidget(row, 4, mode_combo)

    def _populate_table(self, rules: list[MappingRule]) -> None:
        self.mappings_table.setRowCount(0)
        for rule in rules:
            self._append_rule_row(rule)

    def _collect_table_rules(self) -> list[MappingRule]:
        rules: list[MappingRule] = []
        for row in range(self.mappings_table.rowCount()):
            cb_container = self.mappings_table.cellWidget(row, 0)
            enabled_cb = cb_container.findChild(QCheckBox) if cb_container else None
            source_combo = self.mappings_table.cellWidget(row, 1)
            target_edit = self.mappings_table.cellWidget(row, 2)
            scope_combo = self.mappings_table.cellWidget(row, 3)
            mode_combo = self.mappings_table.cellWidget(row, 4)

            source_text = (
                source_combo.currentText().strip() if isinstance(source_combo, QComboBox) else ""
            )
            target_text = target_edit.text().strip() if isinstance(target_edit, QLineEdit) else ""
            if not source_text and not target_text:
                continue

            raw_scope = (
                str(scope_combo.currentData())
                if isinstance(scope_combo, QComboBox)
                else Scope.TRACK.value
            )
            raw_mode = (
                str(mode_combo.currentData())
                if isinstance(mode_combo, QComboBox)
                else WriteMode.APPEND.value
            )
            rules.append(
                MappingRule.from_dict(
                    {
                        "enabled": enabled_cb.isChecked() if enabled_cb else True,
                        "source": source_text,
                        "target": target_text,
                        "scope": raw_scope,
                        "mode": raw_mode,
                    }
                )
            )
        return rules

    def _on_add_row(self) -> None:
        self._append_rule_row(
            MappingRule(
                enabled=True,
                source="",
                target="",
                scope=Scope.TRACK,
                mode=WriteMode.APPEND,
            )
        )

    def _on_remove_selected_rows(self) -> None:
        sel_model = self.mappings_table.selectionModel()
        if sel_model is None:
            return
        rows = sorted({idx.row() for idx in sel_model.selectedRows()}, reverse=True)
        if not rows and self.mappings_table.currentRow() >= 0:
            rows = [self.mappings_table.currentRow()]
        for row in rows:
            self.mappings_table.removeRow(row)

    def _on_reset_default_rows(self) -> None:
        self._populate_table(list(DEFAULT_MAPPINGS))

    def load(self) -> None:
        self.token_input.setText(self.plugin_config.api_token)
        self.use_mb_urls_cb.setChecked(self.plugin_config.use_mb_urls)
        self.enable_search_cb.setChecked(self.plugin_config.enable_search)
        self.min_search_score_spin.setValue(self.plugin_config.min_search_score)
        self.use_anv_cb.setChecked(self.plugin_config.use_anv)
        self.expose_script_vars_cb.setChecked(self.plugin_config.expose_script_vars)
        self._populate_table(self.plugin_config.mappings)

    def save(self) -> None:
        self.plugin_config.api_token = self.token_input.text()
        self.plugin_config.use_mb_urls = self.use_mb_urls_cb.isChecked()
        self.plugin_config.enable_search = self.enable_search_cb.isChecked()
        self.plugin_config.min_search_score = self.min_search_score_spin.value()
        self.plugin_config.use_anv = self.use_anv_cb.isChecked()
        self.plugin_config.expose_script_vars = self.expose_script_vars_cb.isChecked()
        self.plugin_config.mappings = self._collect_table_rules()

        PluginConfig.sync_script_variables(self.api)
        configure_discogs_rate_limit(has_token=bool(self.plugin_config.api_token))
