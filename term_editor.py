"""分类、批量导入和启用状态的交互。数据转换集中在 glossary.py。"""

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from glossary import DEFAULT_CATEGORY, effective_glossary, make_term, normalize_terms, parse_line
from ui import _button, _Choice, _label


class TermForm(QDialog):
    """新建和编辑共用同一套校验，批量粘贴失败时不改动现有词库。"""

    def __init__(self, parent, row=None, bulk=False):
        super().__init__(parent)
        self.original = row
        self.bulk = bulk
        self.result_rows = []
        self.setWindowTitle("批量添加" if bulk else "编辑术语" if row else "添加术语")
        self.resize(435, 370)
        form = QVBoxLayout(self)
        form.setContentsMargins(18, 18, 18, 18)
        form.setSpacing(9)
        form.addWidget(_label("分类  ·  可输入新名称"))
        self.category = QComboBox()
        self.category.setEditable(True)
        self.category.setAccessibleName("术语分类")
        self.category.addItems(parent.categories)
        self.category.setCurrentText(
            row["category"] if row else parent.group.currentData() or DEFAULT_CATEGORY
        )
        form.addWidget(self.category)
        if bulk:
            self.entries = QPlainTextEdit()
            self.entries.setAccessibleName("批量术语")
            self.entries.setPlaceholderText("每行一条 原文=译文\n配信=直播\nおつかれさま=辛苦了")
            self.entries.setTabChangesFocus(True)
            form.addWidget(self.entries)
        else:
            self.source = QLineEdit()
            self.target = QLineEdit()
            for key, label, edit in (
                ("source", "原文", self.source),
                ("target", "固定译文", self.target),
            ):
                form.addWidget(_label(label))
                edit.setAccessibleName(label)
                edit.setText(row[key] if row else "")
                form.addWidget(edit)
            self.source.setFocus()
        self.enabled = QCheckBox("启用词条")
        self.enabled.setChecked(row["enabled"] if row else True)
        form.addWidget(self.enabled)
        self.feedback = _label()
        self.feedback.setWordWrap(True)
        form.addWidget(self.feedback)
        buttons = QHBoxLayout()
        cancel = _button("取消")
        cancel.clicked.connect(self.reject)
        ok = _button("完成")
        ok.setObjectName("action")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        form.addLayout(buttons)

    def accept(self):
        group = self.category.currentText().strip() or DEFAULT_CATEGORY
        known = {
            t["source"]
            for t in self.parent().entries
            if t is not self.original and t["category"] == group
        }
        if self.bulk:
            pairs = [
                parse_line(line) for line in self.entries.toPlainText().splitlines() if line.strip()
            ]
        else:
            pairs = [(self.source.text(), self.target.text())]
        if not pairs:
            self.feedback.setText("请粘贴术语，每行一条。")
            return
        additions = []
        for i, (source, target) in enumerate(pairs, 1):
            try:
                term = make_term(source, target, group, self.enabled.isChecked())
                if term["source"] in known:
                    raise ValueError("此分类已有相同原文，请直接编辑原词条。")
            except ValueError as error:
                self.feedback.setText(f"第 {i} 条，{error}" if self.bulk else str(error))
                return
            known.add(term["source"])
            additions.append(term)
        self.result_rows = additions
        super().accept()


class TermLibrary(QWidget):
    def __init__(self):
        super().__init__()
        self.entries = []
        self.disabled = set()
        content = QVBoxLayout(self)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(12)
        tools = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索原文、译文或分类")
        self.search.setAccessibleName("搜索术语")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.group = _Choice("按分类筛选", [("全部分类", "")])
        self.group.currentIndexChanged.connect(self._filter)
        self.enabled = QCheckBox("启用分类")
        self.enabled.setToolTip("选择具体分类后切换，不影响单条术语的开关。")
        self.enabled.clicked.connect(self._toggle_group)
        tools.addWidget(self.search, 2)
        tools.addWidget(self.group, 1)
        tools.addWidget(self.enabled)
        content.addLayout(tools)
        card = QFrame()
        card.setObjectName("paper")
        body = QVBoxLayout(card)
        body.setContentsMargins(8, 8, 8, 8)
        self.table = QTableWidget(0, 4)
        self.table.setAccessibleName("术语表")
        self.table.setHorizontalHeaderLabels(["启用", "原文", "固定译文", "分类"])
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(36)
        head = self.table.horizontalHeader()
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        head.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 60)
        self.table.itemChanged.connect(self._toggle_term)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.cellDoubleClicked.connect(lambda _, col: self._edit() if col else None)
        body.addWidget(self.table)
        self.hint = _label()
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setWordWrap(True)
        body.addWidget(self.hint)
        content.addWidget(card, 1)

        buttons = QHBoxLayout()
        self.count = _label()
        self.add = _button("添加术语")
        self.add.clicked.connect(lambda: self._edit(new=True))
        self.paste = _button("批量添加")
        self.paste.clicked.connect(lambda: self._edit(new=True, bulk=True))
        self.modify = _button("编辑")
        self.modify.clicked.connect(self._edit)
        self.remove = _button("移除")
        self.remove.clicked.connect(self._remove)
        for btn in (self.add, self.paste, self.modify, self.remove):
            btn.setAutoDefault(False)
            buttons.addWidget(btn)
        buttons.addStretch()
        buttons.addWidget(self.count)
        content.addLayout(buttons)
        note = _label("仅参考已启用且匹配原文的术语。先选分类可整组开关，同名词条以后添加的为准。")
        note.setWordWrap(True)
        content.addWidget(note)
        self.load({})

    @property
    def categories(self):
        return sorted({term["category"] for term in self.entries}, key=str.casefold)

    def load(self, values):
        self.entries = normalize_terms(values)
        self.disabled = set(values.get("disabled_categories") or [])
        self.search.clear()
        self._redraw("")

    def values(self):
        data = dict(
            terms=[dict(t) for t in self.entries],
            disabled_categories=sorted(self.disabled.intersection(self.categories)),
        )
        data["glossary"] = effective_glossary(data)
        return data

    def _redraw(self, group):
        with QSignalBlocker(self.group):
            self.group.clear()
            self.group.addItem("全部分类", "")
            for name in self.categories:
                self.group.addItem(name + (" · 已停用" if name in self.disabled else ""), name)
            self.group.setCurrentIndex(max(0, self.group.findData(group)))
        with QSignalBlocker(self.table):
            self.table.clearContents()
            self.table.setRowCount(len(self.entries))
            for i, term in enumerate(self.entries):
                toggle = QTableWidgetItem()
                toggle.setCheckState(
                    Qt.CheckState.Checked if term["enabled"] else Qt.CheckState.Unchecked
                )
                self.table.setItem(i, 0, toggle)
                for col, name in enumerate(("source", "target", "category"), 1):
                    label = term[name]
                    if name == "category" and label in self.disabled:
                        label += " · 已停用"
                    self.table.setItem(i, col, QTableWidgetItem(label))
        self._filter()

    def _filter(self):
        group = self.group.currentData()
        self.enabled.setEnabled(bool(group))
        self.enabled.setChecked(bool(group) and group not in self.disabled)
        search = self.search.text().strip().casefold()
        shown = 0
        self.table.clearSelection()
        for i, item in enumerate(self.entries):
            keep = (not group or item["category"] == group) and any(
                search in item[key].casefold() for key in ("source", "target", "category")
            )
            self.table.setRowHidden(i, not keep)
            shown += keep
        self.table.setVisible(bool(shown))
        self.hint.setVisible(not shown)
        self.hint.setText(
            "没有符合条件的术语。"
            if self.entries
            else "添加人名或专有名词，例如「配信 → 直播」。\n旧版的多行术语可用“批量添加”粘贴。"
        )
        self._selection_changed()
        self._refresh_count()

    def _selection_changed(self):
        selected = bool(self.table.selectedItems())
        self.remove.setEnabled(selected)
        self.modify.setEnabled(selected)

    def _refresh_count(self):
        active = sum(t["enabled"] and t["category"] not in self.disabled for t in self.entries)
        self.count.setText(f"已启用 {active} / {len(self.entries)} 条")

    def _toggle_group(self, enabled):
        name = self.group.currentData()
        if enabled:
            self.disabled.discard(name)
        else:
            self.disabled.add(name)
        self._redraw(name)

    def _toggle_term(self, item):
        if item.column() == 0:
            self.entries[item.row()]["enabled"] = item.checkState() == Qt.CheckState.Checked
            self._refresh_count()

    def _remove(self):
        if self.table.selectedItems():
            self.entries.pop(self.table.currentRow())
            self._redraw(self.group.currentData())

    def _edit(self, *, new=False, bulk=False):
        index = self.table.currentRow()
        if not new and (index < 0 or not self.table.selectedItems()):
            return
        form = TermForm(self, None if new else self.entries[index], bulk)
        if form.exec():
            if new:
                index = len(self.entries)
                self.entries.extend(form.result_rows)
            else:
                self.entries[index] = form.result_rows[0]
            self.search.clear()
            group = self.group.currentData()
            self._redraw(self.entries[index]["category"] if group else "")
            self.table.selectRow(index)
        form.deleteLater()
