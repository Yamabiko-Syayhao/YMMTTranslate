"""翻译设置。对话框内所有变更先暂存，仅按下“保存设置”后更新主窗口。"""

from pathlib import Path
from threading import Thread

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from glossary import normalize_terms
from market import PROVIDERS, fetch_models, service_base
from term_editor import TermLibrary
from ui import _button, _Choice, _label


def _input(title, hint=""):
    field = QLineEdit()
    field.setAccessibleName(title)
    field.setPlaceholderText(hint or title)
    field.setClearButtonEnabled(True)
    return field


def _actions(dialog, title):
    row = QHBoxLayout()
    cancel = _button("取消")
    cancel.clicked.connect(dialog.reject)
    save = _button(title)
    save.setObjectName("action")
    save.clicked.connect(dialog.accept)
    save.setDefault(True)
    row.addStretch()
    row.addWidget(cancel)
    row.addWidget(save)
    return row


class TranslationDialog(QDialog):
    """接收旧配置、切换收藏的模型，独立提供可取消的模型查询和术语编辑。"""

    _models_ready = pyqtSignal(int, object, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("翻译设置")
        self.resize(644, min(580, self.screen().availableGeometry().height() - 50))
        self._request_id = 0
        self._loading = False
        self._profiles = []
        self._models_ready.connect(self._display_models)
        self.finished.connect(self._invalidate)
        tick = (Path(__file__).parent / "assets" / "term-check.svg").as_posix()
        self.setStyleSheet(
            """
            QListWidget::item {padding: 7px; border-radius: 5px;}
            QListWidget::item:hover, QTableWidget::item:hover {background: rgba(134,110,232,28);}
            QListWidget::item:selected, QTableWidget::item:selected {background: rgba(134,110,232,62);}
            QTableWidget {background: transparent; border: none; outline: 0;}
            QTableWidget::indicator, QCheckBox::indicator {
                width: 16px; height: 16px; border-radius: 4px; border: 1px solid #8289a5;
                background: transparent;
            }
            QTableWidget::indicator:checked, QCheckBox::indicator:checked {
                background: #7662d6; border-color: #7662d6; image: url("TICK");
            }
        """.replace("TICK", tick)
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        tabs = QHBoxLayout()
        self.tab_buttons = QButtonGroup(self)
        for i, name in enumerate(("模型市场", "术语表")):
            btn = _button(name, checkable=True)
            btn.setAutoDefault(False)
            self.tab_buttons.addButton(btn, i)
            tabs.addWidget(btn)
        self.tab_buttons.button(0).setChecked(True)
        tabs.addStretch()
        self.import_btn = _button("导入 1.6 配置", flat=True)
        self.import_btn.clicked.connect(parent.importRequested.emit)
        tabs.addWidget(self.import_btn)
        layout.addLayout(tabs)

        self.pages = QStackedWidget()
        market = QWidget()
        content = QVBoxLayout(market)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(12)
        control = QHBoxLayout()
        self.engine = _Choice("翻译服务", [("本地日译中", "local"), ("模型接口", "api")])
        self.saved = _Choice("收藏的模型", [])
        self.saved.activated.connect(self._use_saved)
        self.star = _button("收藏")
        self.star.clicked.connect(self._toggle_favorite)
        control.addWidget(self.engine, 2)
        control.addWidget(self.saved, 3)
        control.addWidget(self.star)
        content.addLayout(control)

        self.services = QStackedWidget()
        self.services.addWidget(self._local_panel())
        self.api_fields = self._api_panel()
        self.services.addWidget(self.api_fields)
        self.engine.currentIndexChanged.connect(self._change_engine)
        content.addWidget(self.services)
        self.pages.addWidget(market)
        self.glossary = TermLibrary()
        self.pages.addWidget(self.glossary)
        self.tab_buttons.idClicked.connect(self.pages.setCurrentIndex)
        self.pages.currentChanged.connect(lambda i: self.import_btn.setVisible(i == 0))
        layout.addWidget(self.pages, 1)
        self.import_note = _label()
        self.import_note.setWordWrap(True)
        self.import_note.hide()
        actions = _actions(self, "保存设置")
        actions.insertWidget(0, self.import_note, 1)
        layout.addLayout(actions)
        self._fill_saved()
        self._change_engine()

    def _local_panel(self):
        panel = QWidget()
        content = QVBoxLayout(panel)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(14)
        card = QFrame()
        card.setObjectName("paper")
        body = QVBoxLayout(card)
        body.setContentsMargins(18, 18, 18, 18)
        body.setSpacing(8)
        body.addWidget(_label("内置日译中   ·   Marian INT8", "title"))
        self.local_note = _label("日语 → 简体中文。无需密钥，翻译在本机完成。")
        self.local_note.setWordWrap(True)
        body.addWidget(self.local_note)
        content.addWidget(card)
        content.addSpacing(8)
        content.addWidget(_label("选择其他模型服务", "title"))
        providers = QGridLayout()
        for i, (name, url) in enumerate(PROVIDERS.items()):
            btn = _button(name)
            btn.setMinimumHeight(48)
            btn.setToolTip(url or "连接其他兼容 Chat Completions 的模型服务")
            btn.clicked.connect(lambda _, base=url: self._pick_service(base))
            providers.addWidget(btn, i // 2, i % 2)
        content.addLayout(providers)
        help_text = _label(
            "模型接口可参考最近三条双语定稿。在线服务会接收字幕文本，可能按请求计费。"
        )
        help_text.setWordWrap(True)
        content.addWidget(help_text)
        content.addStretch()
        return panel

    def _api_panel(self):
        panel = QWidget()
        form = QGridLayout(panel)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(9)
        self.provider = _Choice("服务商", PROVIDERS.items())
        self.provider.setCurrentIndex(self.provider.findData(""))
        self.provider.activated.connect(lambda _: self._pick_service(self.provider.currentData()))
        self.fields = {
            "api_base": _input("服务地址", "服务地址，例如 https://…/v1"),
            "api_key": _input("API 密钥", "API 密钥，本机服务可留空"),
            "model": _input("模型 ID", "选择下方模型，或手动填写模型 ID"),
        }
        self.fields["api_key"].setEchoMode(QLineEdit.EchoMode.Password)
        self.fields["api_base"].textChanged.connect(self._base_changed)
        self.fields["api_key"].textChanged.connect(self._invalidate)
        self.fields["model"].textChanged.connect(self._sync_favorite)
        self.refresh = _button("获取模型")
        self.refresh.clicked.connect(self._request_models)
        self.search = _input("搜索模型", "搜索名称或模型 ID")
        self.search.textChanged.connect(self._filter_models)
        self.notice = _label()
        self.notice.setWordWrap(True)
        card = QFrame()
        card.setObjectName("paper")
        results = QVBoxLayout(card)
        results.setContentsMargins(9, 9, 9, 9)
        self.catalog = QListWidget()
        self.catalog.setAccessibleName("可用模型")
        self.catalog.setUniformItemSizes(True)
        self.catalog.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.catalog.currentItemChanged.connect(self._select_model)
        self.catalog.itemClicked.connect(self._select_model)
        results.addWidget(self.search)
        results.addWidget(self.notice)
        results.addWidget(self.catalog, 1)
        form.addWidget(self.provider, 0, 0)
        form.addWidget(self.fields["api_base"], 0, 1, 1, 2)
        form.addWidget(self.fields["api_key"], 1, 0, 1, 2)
        form.addWidget(self.refresh, 1, 2)
        form.addWidget(self.fields["model"], 2, 0, 1, 3)
        form.addWidget(card, 3, 0, 1, 3)
        info = _label("仅查询当前服务的目录。翻译时会发送字幕和短期上下文，服务可能计费。")
        info.setWordWrap(True)
        form.addWidget(info, 4, 0, 1, 3)
        form.setColumnStretch(0, 2)
        form.setColumnStretch(1, 4)
        form.setRowStretch(3, 1)
        self._invalidate()
        return panel

    def _change_engine(self):
        self.services.setCurrentIndex(self.engine.currentIndex())
        self.star.setVisible(self.engine.currentData() == "api")
        if self.engine.currentData() == "local":
            self._invalidate()
        self._sync_favorite()

    def _pick_service(self, base):
        self.engine.setCurrentIndex(1)
        self.fields["api_base"].setText(base)
        self.fields["api_key" if base else "api_base"].setFocus()

    def _base_changed(self, value):
        idx = self.provider.findData(value.strip().rstrip("/"))
        self.provider.setCurrentIndex(idx if idx >= 0 else self.provider.findData(""))
        if not self._loading:
            # 地址一旦改动，旧服务的密钥不能跟着发给新服务。
            self.fields["api_key"].clear()
            self.fields["model"].clear()
        self._invalidate()
        self._sync_favorite()

    def _invalidate(self):
        self._request_id += 1
        self.catalog.clear()
        self.search.clear()
        self.search.setEnabled(False)
        self.refresh.setEnabled(True)
        self.notice.setText("点击“获取模型”查询目录，再选择一个支持对话的模型。")

    def _request_models(self):
        try:
            target = service_base(self.fields["api_base"].text())
        except ValueError as error:
            self.notice.setText(str(error))
            return
        self._invalidate()
        request_id = self._request_id
        key = self.fields["api_key"].text().strip()
        self.notice.setText("正在获取模型…")
        self.refresh.setEnabled(False)
        send = self._models_ready.emit

        def query():
            models, error = [], ""
            try:
                models = fetch_models(target, key)
            except ValueError as exc:
                error = str(exc)
            except Exception:
                error = "无法获取模型，请检查地址，或直接填写模型 ID。"
            try:
                send(request_id, models, error)
            except RuntimeError:
                # 用户在查询完成前关闭了弹窗，Qt 已释放接收端。
                pass

        Thread(target=query, name="model-list", daemon=True).start()

    def _display_models(self, request_id, models, error):
        # 异步目录在旧请求结束前可能已换服务，或用户已取消设置。
        if self._request_id != request_id:
            return
        self.refresh.setEnabled(True)
        if error:
            self.notice.setText(error)
            return
        self.search.setEnabled(True)
        for model in models:
            label = f"{model.id}    ·    {model.title}" if model.title else model.id
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, model.id)
            self.catalog.addItem(item)
        self._filter_models()
        self.search.setFocus()

    def _select_model(self, item):
        if item is not None:
            self.fields["model"].setText(item.data(Qt.ItemDataRole.UserRole))
            self.fields["model"].setCursorPosition(0)

    def _filter_models(self):
        key = self.search.text().casefold().strip()
        count = 0
        for i in range(self.catalog.count()):
            item = self.catalog.item(i)
            item.setHidden(key not in item.text().casefold())
            count += not item.isHidden()
        self.notice.setText(
            f"共 {count} 个结果，请选择支持对话的模型。" if count else "没有匹配的模型。"
        )

    def _connection(self):
        fields = {key: editor.text().strip() for key, editor in self.fields.items()}
        if fields["api_base"]:
            fields["api_base"] = service_base(fields["api_base"])
        return fields

    def _fill_saved(self):
        self.saved.clear()
        self.saved.addItem(f"切换收藏的模型（{len(self._profiles)}）")
        for profile in self._profiles:
            self.saved.addItem(profile["name"])
        self.saved.setEnabled(bool(self._profiles))
        self._sync_favorite()

    def _use_saved(self, index):
        if index > 0:
            self.load(dict(self._profiles[index - 1], engine="api"))
        else:
            # 第一行是提示文字。选中它不能改变当前模型的收藏状态。
            self._sync_favorite()

    def _sync_favorite(self):
        try:
            fields = self._connection()
        except ValueError:
            fields = {}
        name = fields.get("model") if self.engine.currentData() == "api" else None
        index = next(
            (
                i + 1
                for i, p in enumerate(self._profiles)
                if name and p["model"] == name and p["api_base"] == fields["api_base"]
            ),
            0,
        )
        self.saved.setCurrentIndex(index)
        self.star.setText("移除收藏" if index else "加入收藏")
        self.star.setEnabled(bool(name and fields["api_base"]))

    def _toggle_favorite(self):
        index = self.saved.currentIndex()
        if index:
            self._profiles.pop(index - 1)
        else:
            fields = self._connection()
            provider = next(
                (k for k, v in PROVIDERS.items() if v == fields["api_base"]),
                fields["api_base"].split("/")[2],
            )
            self._profiles.append(dict(fields, name=f"{provider} · {fields['model']}"))
        self._fill_saved()

    def load(self, values):
        if "engine" in values:
            self.engine.setCurrentIndex(max(0, self.engine.findData(values["engine"])))
        if "profiles" in values:
            self._profiles = [
                dict(p)
                for p in values["profiles"]
                if isinstance(p, dict)
                and all(isinstance(p.get(k), str) for k in ("name", "api_key", "api_base", "model"))
            ]
            self._fill_saved()
        if "api_base" in values:
            self.fields["api_key"].clear()
            self.fields["model"].clear()
        self._loading = True
        for key, editor in self.fields.items():
            if key in values:
                editor.setText(values[key] or "")
        self._loading = False
        self._sync_favorite()
        if "glossary" in values or "terms" in values:
            self.glossary.load(values)

    def stage_import(self, profile):
        """旧版配置只合并到编辑中的副本，取消对话框即可放弃。"""
        messages = []
        if profile.get("api_base") and profile.get("model"):
            self.load(dict(engine="api", **{k: profile.get(k, "") for k in self.fields}))
            messages.append("已载入 1.6 模型")
            if profile.get("credential_warning"):
                messages.append("旧密钥无法解密，请重新填写")

        incoming = normalize_terms(profile)
        if incoming:
            # 不按分类去重。即使新词所在分类已停用，也不能让旧词从其他分类重新生效。
            current = self.glossary.values()
            known = {item["source"] for item in current["terms"]}
            additions = {item["source"]: item for item in incoming if item["source"] not in known}
            if additions:
                current["terms"].extend(additions.values())
                self.glossary.load(current)
            messages.append(f"新增 {len(additions)} 条术语")
            skipped = len(incoming) - len(additions)
            if skipped:
                messages.append(f"跳过 {skipped} 条重复原文")
        messages.append("保存后生效")
        self.import_note.setText("，".join(messages) + "。")
        self.import_note.show()

    def accept(self):
        try:
            fields = self._connection()
            if self.engine.currentData() == "api" and not (fields["api_base"] and fields["model"]):
                raise ValueError("请填写服务地址，并选择或填写模型 ID。")
        except ValueError as error:
            self.tab_buttons.button(0).click()
            if self.engine.currentData() == "local":
                # 允许切回本地，即使曾经输入过未完成的自定义地址。
                self.fields["api_base"].clear()
            else:
                self.notice.setText(str(error))
                return
        super().accept()

    def values(self):
        fields = self._connection()
        index = self.saved.currentIndex()
        # 只同步用户主动编辑的密钥。载入旧配置或解密失败不能抹掉同名收藏中的有效密钥。
        if index and self.engine.currentData() == "api" and self.fields["api_key"].isModified():
            self._profiles[index - 1].update(fields)
        return dict(
            fields,
            engine=self.engine.currentData(),
            profiles=list(self._profiles),
            **self.glossary.values(),
        )
