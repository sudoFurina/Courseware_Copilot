import sys
import os
import json
import time
import threading
from pathlib import Path
from datetime import datetime

from PyQt5.QtWidgets import *
from PyQt5.QtCore import *
from PyQt5.QtGui import *

# 导入你的后端模块
from extractor import extract_text
from search_engine import (
    scan_files, build_documents_with_cache, search_documents,
    generate_tags, recommend_related, fast_search_documents
)
from agent_core import generate_review_questions

# ================== 配置 ==================
BASE_DIR = Path(__file__).resolve().parent
HISTORY_FILE = BASE_DIR / "history.json"
REVIEW_FILE = BASE_DIR / "review_list.json"
LEADERBOARD_FILE = BASE_DIR / "leaderboard.json"
APP_STATE_FILE = BASE_DIR / "app_state.json"

LEVELS = [
    (0, "青铜检索员"),
    (3, "白银知识猎人"),
    (8, "黄金资料官"),
    (15, "铂金总结师"),
    (25, "钻石复习王"),
    (40, "最强课件 Agent"),
]

# ================== 文件类型颜色配置 ==================
FILE_TYPE_COLORS = {
    ".pdf": {"bg": "#EF4444", "label": "PDF", "emoji": "📕"},
    ".pptx": {"bg": "#F59E0B", "label": "PPT", "emoji": "📊"},
    ".docx": {"bg": "#3B82F6", "label": "DOC", "emoji": "📝"},
    ".txt": {"bg": "#6B7280", "label": "TXT", "emoji": "📄"},
    ".md": {"bg": "#8B5CF6", "label": "MD", "emoji": "📘"},
}
DEFAULT_FILE_COLOR = {"bg": "#9CA3AF", "label": "FILE", "emoji": "📄"}

def get_file_type_badge(suffix):
    suffix = suffix.lower() if suffix else ""
    for ext, info in FILE_TYPE_COLORS.items():
        if suffix.endswith(ext):
            return info
    return DEFAULT_FILE_COLOR

# ================== 工具函数 ==================
def load_review_list():
    if not REVIEW_FILE.exists():
        return []
    try:
        return json.loads(REVIEW_FILE.read_text(encoding='utf-8'))
    except:
        return []

def save_review_list(data):
    REVIEW_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')

def add_review_item(item_type, content, filename=None):
    if item_type not in ("keyword", "file") or not content:
        return "invalid"
    items = load_review_list()
    for existing in items:
        if existing.get("type") == item_type and existing.get("content") == content:
            return "exists"
    new_item = {"type": item_type, "content": content, "filename": filename or content}
    items.append(new_item)
    save_review_list(items[:50])
    return "added"

def remove_review_item(index):
    items = load_review_list()
    if 0 <= index < len(items):
        items.pop(index)
        save_review_list(items)
        return True
    return False

def load_history():
    if not HISTORY_FILE.exists():
        return []
    try:
        return json.loads(HISTORY_FILE.read_text(encoding='utf-8'))
    except:
        return []

def save_history(query):
    if not query.strip():
        return
    history = load_history()
    history = [h for h in history if h != query]
    history.insert(0, query)
    HISTORY_FILE.write_text(json.dumps(history[:20], ensure_ascii=False, indent=2), encoding='utf-8')

def load_leaderboard():
    if not LEADERBOARD_FILE.exists():
        return {}
    try:
        return json.loads(LEADERBOARD_FILE.read_text(encoding='utf-8'))
    except:
        return {}

def save_leaderboard(data):
    LEADERBOARD_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')

def load_app_state():
    if not APP_STATE_FILE.exists():
        return {}
    try:
        return json.loads(APP_STATE_FILE.read_text(encoding='utf-8'))
    except Exception:
        return {}

def save_app_state(data):
    old = load_app_state()
    old.update(data)
    APP_STATE_FILE.write_text(json.dumps(old, ensure_ascii=False, indent=2), encoding='utf-8')

def strip_mark_tags(text):
    import re
    return re.sub(r'</?mark>', '', text or '')

def get_level_name(search_count, review_count):
    points = search_count + review_count * 2
    level_name = LEVELS[0][1]
    for threshold, name in LEVELS:
        if points >= threshold:
            level_name = name
    return level_name

def get_achievements(search_count, review_count, docs_count, agent_used=False):
    achievements = []
    if docs_count > 0: achievements.append("🏅 首次索引")
    if search_count >= 5: achievements.append("🔍 搜索达人")
    if review_count >= 3: achievements.append("📚 复习启动")
    if agent_used: achievements.append("🤖 Agent 体验官")
    return achievements


# ================== 相关文件对话框 ==================
class RelatedFilesDialog(QDialog):
    def __init__(self, parent, current_result, documents, title="相关文件"):
        super().__init__(parent)
        self.setWindowTitle(f"📎 {title}")
        self.setGeometry(200, 200, 700, 450)
        self.setModal(True)
        
        layout = QVBoxLayout(self)
        
        info_label = QLabel(f"基于标签重合度推荐的相关文件（当前文件：{current_result.get('filename', '未知')}）")
        info_label.setWordWrap(True)
        layout.addWidget(info_label)
        
        self.list_widget = QListWidget()
        self.list_widget.itemDoubleClicked.connect(self.on_item_double_clicked)
        layout.addWidget(self.list_widget)
        
        related = recommend_related(current_result, documents, top_n=10)
        
        if not related:
            self.list_widget.addItem("没有找到相关文件")
        else:
            for doc in related:
                filename = doc.get("filename", "未知文件")
                path = doc.get("path", "")
                tags = ", ".join(doc.get("tags", [])[:3])
                item_text = f"📄 {filename}"
                if tags:
                    item_text += f"  [标签: {tags}]"
                item = QListWidgetItem(item_text)
                item.setData(Qt.UserRole, path)
                self.list_widget.addItem(item)
        
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.accept)
        layout.addWidget(btn_close)
    
    def on_item_double_clicked(self, item):
        path = item.data(Qt.UserRole)
        if path and os.path.exists(path):
            os.startfile(path)
        else:
            QMessageBox.warning(self, "提示", "文件不存在")


# ================== 主窗口 ==================
class CoursewareApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.documents = []
        self.current_folder = ""
        self.results = []
        self.agent_used = False
        self.review_cache = {}
        self.current_theme = load_app_state().get("theme", "light")
        self.is_dark = self.current_theme == "dark"
        
        self.embedding_status = "idle"
        self.build_thread = None
        
        # 无边框窗口
        self.setWindowFlags(Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        
        self.setAcceptDrops(True)
        self.init_ui()
        self.apply_styles()
        self.setup_shortcuts()
        self.refresh_review_list()
        self.restore_last_state()
        self.update_stats()

    def init_ui(self):
        self.setWindowTitle("📚 Courseware Copilot - 桌面完整版")
        self.setGeometry(40, 40, 1500, 920)

        central = QWidget()
        central.setObjectName("centralContainer")
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ===== 1. 自定义标题栏 =====
        self.title_bar = QWidget()
        self.title_bar.setObjectName("titleBar")
        self.title_bar.setFixedHeight(56)
        title_layout = QHBoxLayout(self.title_bar)
        title_layout.setContentsMargins(16, 8, 16, 8)
        title_layout.setSpacing(12)

        app_icon = QLabel("📚")
        app_icon.setStyleSheet("font-size: 22px;")
        title_layout.addWidget(app_icon)

        app_title = QLabel("Courseware Copilot")
        app_title.setObjectName("appTitle")
        app_title.setStyleSheet("font-size: 18px; font-weight: 700;")
        title_layout.addWidget(app_title)

        version_label = QLabel("v1.0")
        version_label.setObjectName("versionLabel")
        version_label.setStyleSheet("color: #9CA3AF; font-size: 13px; font-weight: 400;")
        title_layout.addWidget(version_label)

        title_layout.addStretch()

        shortcut_hint = QLabel("⌨️ Ctrl+K 搜索  ·  Ctrl+R 重建  ·  Ctrl+D 主题")
        shortcut_hint.setObjectName("shortcutHint")
        shortcut_hint.setStyleSheet("color: #9CA3AF; font-size: 12px;")
        title_layout.addWidget(shortcut_hint)

        title_layout.addStretch()

        # 主题切换按钮
        self.theme_toggle_btn = QPushButton("🌙")
        self.theme_toggle_btn.setObjectName("themeToggleBtn")
        self.theme_toggle_btn.setFixedSize(38, 38)
        self.theme_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.theme_toggle_btn.clicked.connect(self.toggle_dark_theme)
        title_layout.addWidget(self.theme_toggle_btn)

        # 最小化按钮
        self.min_btn = QPushButton("─")
        self.min_btn.setObjectName("titleBarBtn")
        self.min_btn.setFixedSize(38, 38)
        self.min_btn.setCursor(Qt.PointingHandCursor)
        self.min_btn.clicked.connect(self.showMinimized)
        title_layout.addWidget(self.min_btn)

        # ===== 新增：最大化/还原按钮 =====
        self.max_btn = QPushButton("⧉")
        self.max_btn.setObjectName("titleBarBtn")
        self.max_btn.setFixedSize(38, 38)
        self.max_btn.setCursor(Qt.PointingHandCursor)
        self.max_btn.clicked.connect(self.toggle_maximize)
        title_layout.addWidget(self.max_btn)

        # 关闭按钮
        self.close_btn = QPushButton("✕")
        self.close_btn.setObjectName("titleBarCloseBtn")
        self.close_btn.setFixedSize(38, 38)
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.clicked.connect(self.close)
        title_layout.addWidget(self.close_btn)

        main_layout.addWidget(self.title_bar)

        # 分割线
        separator = QFrame()
        separator.setObjectName("titleSeparator")
        separator.setFrameShape(QFrame.HLine)
        separator.setFixedHeight(1)
        main_layout.addWidget(separator)

        # ===== 2. 主内容区域 =====
        content_widget = QWidget()
        content_widget.setObjectName("contentWidget")
        content_layout = QHBoxLayout(content_widget)
        content_layout.setContentsMargins(14, 14, 14, 14)
        content_layout.setSpacing(18)

        # 左侧面板
        left_panel = QWidget()
        left_panel.setObjectName("leftPanel")
        left_panel.setFixedWidth(450)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setSpacing(14)

        title1 = QLabel("📁 资料库控制台")
        title1.setObjectName("panelTitle")
        left_layout.addWidget(title1)

        self.folder_edit = QLineEdit()
        self.folder_edit.setPlaceholderText("选择课件文件夹...")
        self.folder_edit.returnPressed.connect(self.build_index)
        left_layout.addWidget(self.folder_edit)

        btn_browse = QPushButton("📂 浏览文件夹")
        btn_browse.clicked.connect(self.browse_folder)
        left_layout.addWidget(btn_browse)

        btn_build = QPushButton("🚀 构建资料库索引")
        btn_build.setObjectName("primaryBtn")
        btn_build.clicked.connect(lambda: self.build_index(fast_mode=True))
        left_layout.addWidget(btn_build)

        self.embedding_label = QLabel("⚡ 快速索引就绪，后台解析中...")
        self.embedding_label.setObjectName("statusLabel")
        self.embedding_label.setWordWrap(True)
        self.embedding_label.setVisible(False)
        left_layout.addWidget(self.embedding_label)

        self.stat_label = QLabel("📊 尚未加载资料库")
        self.stat_label.setWordWrap(True)
        left_layout.addWidget(self.stat_label)

        theme_layout = QHBoxLayout()
        theme_layout.addWidget(QLabel("🎨 主题:"))
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["明亮学院风", "深色专注风", "星空华丽风"])
        theme_map = {"light": 0, "dark": 1, "star": 2}
        self.theme_combo.setCurrentIndex(theme_map.get(self.current_theme, 0))
        self.theme_combo.currentIndexChanged.connect(self.change_theme)
        theme_layout.addWidget(self.theme_combo)
        left_layout.addLayout(theme_layout)

        left_layout.addWidget(HSeparator())

        title2 = QLabel("📌 我的复习台")
        title2.setObjectName("panelTitle")
        left_layout.addWidget(title2)

        add_layout = QHBoxLayout()
        self.add_kw_input = QLineEdit()
        self.add_kw_input.setPlaceholderText("输入知识点...")
        add_layout.addWidget(self.add_kw_input)
        btn_add_kw = QPushButton("➕ 节点")
        btn_add_kw.clicked.connect(self.add_keyword_review)
        add_layout.addWidget(btn_add_kw)
        left_layout.addLayout(add_layout)

        add_file_layout = QHBoxLayout()
        self.add_file_input = QLineEdit()
        self.add_file_input.setPlaceholderText("输入文件路径...")
        add_file_layout.addWidget(self.add_file_input)
        btn_add_file = QPushButton("📄 锚定")
        btn_add_file.clicked.connect(self.add_file_review)
        add_file_layout.addWidget(btn_add_file)
        left_layout.addLayout(add_file_layout)

        self.review_list_widget = QListWidget()
        self.review_list_widget.setObjectName("reviewList")
        self.review_list_widget.itemClicked.connect(self.on_review_item_clicked)
        self.review_list_widget.itemDoubleClicked.connect(self.on_review_item_double_clicked)
        self.review_list_widget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.review_list_widget.customContextMenuRequested.connect(self.show_review_context_menu)
        left_layout.addWidget(self.review_list_widget)

        review_btn_layout = QHBoxLayout()
        btn_gen_questions = QPushButton("🎒 生成补给包")
        btn_gen_questions.clicked.connect(self.generate_questions_for_selected)
        review_btn_layout.addWidget(btn_gen_questions)
        btn_remove_review = QPushButton("🗑️ 移除选中")
        btn_remove_review.clicked.connect(self.remove_selected_review)
        review_btn_layout.addWidget(btn_remove_review)
        left_layout.addLayout(review_btn_layout)

        left_layout.addWidget(HSeparator())

        self.level_label = QLabel("🏅 段位：青铜检索员")
        left_layout.addWidget(self.level_label)
        self.achievement_label = QLabel("")
        self.achievement_label.setWordWrap(True)
        left_layout.addWidget(self.achievement_label)
        self.rank_label = QLabel("🏆 排行榜：暂无数据")
        self.rank_label.setWordWrap(True)
        left_layout.addWidget(self.rank_label)
        self.history_label = QLabel("📜 学习轨迹：暂无")
        self.history_label.setWordWrap(True)
        left_layout.addWidget(self.history_label)

        left_layout.addStretch()

        # 右侧面板
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setSpacing(12)

        self.hero_label = QLabel()
        self.hero_label.setObjectName("heroLabel")
        self.hero_label.setWordWrap(True)
        right_layout.addWidget(self.hero_label)

        # 搜索行（ComboBox 带历史）
        search_layout = QHBoxLayout()
        self.search_input = QComboBox()
        self.search_input.setEditable(True)
        self.search_input.setPlaceholderText("搜索课件、知识点、公式、章节……  Ctrl+K 聚焦")
        self.search_input.setObjectName("searchCombo")
        self.search_input.lineEdit().returnPressed.connect(self.do_search)
        self.search_input.setMaxCount(20)
        self._load_search_history()
        search_layout.addWidget(self.search_input)

        self.search_btn = QPushButton("🔍 检索")
        self.search_btn.setObjectName("primaryBtn")
        self.search_btn.clicked.connect(self.do_search)
        search_layout.addWidget(self.search_btn)

        filter_layout = QHBoxLayout()
        filter_layout.addWidget(QLabel("类型:"))
        self.file_type_combo = QComboBox()
        self.file_type_combo.addItems(["全部", ".pptx", ".pdf", ".docx", ".txt", ".md"])
        filter_layout.addWidget(self.file_type_combo)

        filter_layout.addWidget(QLabel("时间:"))
        self.time_filter_combo = QComboBox()
        self.time_filter_combo.addItems(["全部", "最近一天", "最近一周", "最近一个月"])
        filter_layout.addWidget(self.time_filter_combo)

        filter_layout.addWidget(QLabel("模式:"))
        self.match_mode_combo = QComboBox()
        self.match_mode_combo.addItems(["OR", "AND"])
        filter_layout.addWidget(self.match_mode_combo)

        btn_export = QPushButton("📤 导出结果")
        btn_export.clicked.connect(self.export_results)
        filter_layout.addWidget(btn_export)

        btn_clear = QPushButton("🧹 清空")
        btn_clear.clicked.connect(self.clear_search)
        filter_layout.addWidget(btn_clear)
        filter_layout.addStretch()
        right_layout.addLayout(search_layout)
        right_layout.addLayout(filter_layout)

        self.suggestion_label = QLabel("💡 建议：先选择资料库并建立索引，随后输入 1~3 个关键词检索。")
        self.suggestion_label.setObjectName("suggestionLabel")
        self.suggestion_label.setWordWrap(True)
        right_layout.addWidget(self.suggestion_label)

        splitter = QSplitter(Qt.Vertical)
        self.result_area = QScrollArea()
        self.result_area.setWidgetResizable(True)
        self.result_container = QWidget()
        self.result_layout = QVBoxLayout(self.result_container)
        self.result_layout.setAlignment(Qt.AlignTop)
        self.result_layout.setSpacing(14)
        self.result_area.setWidget(self.result_container)
        splitter.addWidget(self.result_area)
        self.display_empty_state()

        review_display_widget = QWidget()
        review_display_layout = QVBoxLayout(review_display_widget)
        review_display_layout.setContentsMargins(0, 0, 0, 0)
        self.display_tab_widget = QTabWidget()
        self.display_tab_widget.setObjectName("displayTabWidget")
        self.review_tab = QWidget()
        review_tab_layout = QVBoxLayout(self.review_tab)
        self.review_questions_text = QTextEdit()
        self.review_questions_text.setReadOnly(True)
        self.review_questions_text.setPlaceholderText("选中左侧复习列表中的知识点，点击「生成补给包」或单击查看相关文件")
        review_tab_layout.addWidget(self.review_questions_text)
        self.display_tab_widget.addTab(self.review_tab, "📝 复习题")
        self.related_files_tab = QWidget()
        related_files_layout = QVBoxLayout(self.related_files_tab)
        self.related_files_list = QListWidget()
        self.related_files_list.itemDoubleClicked.connect(self.on_related_file_double_clicked)
        self.related_files_list.addItem("💡 单击知识点后，这里会显示相关的课件文件")
        related_files_layout.addWidget(self.related_files_list)
        self.display_tab_widget.addTab(self.related_files_tab, "📎 相关文件")
        review_display_layout.addWidget(self.display_tab_widget)
        splitter.addWidget(review_display_widget)
        splitter.setSizes([600, 280])

        right_layout.addWidget(splitter)

        content_layout.addWidget(left_panel, 1)
        content_layout.addWidget(right_panel, 3)

        main_layout.addWidget(content_widget)

        # ===== 标题栏拖拽 + 双击最大化 =====
        self.title_bar.mousePressEvent = self.title_bar_mouse_press
        self.title_bar.mouseMoveEvent = self.title_bar_mouse_move
        self.title_bar.mouseDoubleClickEvent = self.title_bar_mouse_double_click
        self.drag_pos = None

    # ---------- 窗口控制 ----------
    def title_bar_mouse_press(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_pos = event.globalPos()

    def title_bar_mouse_move(self, event):
        if event.buttons() == Qt.LeftButton and self.drag_pos:
            delta = event.globalPos() - self.drag_pos
            self.move(self.pos() + delta)
            self.drag_pos = event.globalPos()

    def title_bar_mouse_double_click(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle_maximize()

    def toggle_maximize(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()
        self.update_window_buttons()

    def update_window_buttons(self):
        """更新最大化按钮图标"""
        if self.isMaximized():
            self.max_btn.setText("□")
            self.max_btn.setToolTip("还原")
        else:
            self.max_btn.setText("⧉")
            self.max_btn.setToolTip("最大化")

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange:
            self.update_window_buttons()
        super().changeEvent(event)

    # ---------- 搜索历史 ----------
    def _load_search_history(self):
        self.search_input.clear()
        history = load_history()
        if history:
            for item in history:
                self.search_input.addItem(item)
            self.search_input.lineEdit().setText(history[0])

    def _add_search_history(self, query):
        if not query.strip():
            return
        save_history(query)
        self.search_input.clear()
        history = load_history()
        for item in history:
            self.search_input.addItem(item)
        self.search_input.lineEdit().setText(query)

    # ---------- 主题 ----------
    def apply_styles(self):
        palettes = {
            "light": {
                "window": "#F5F7FB", "panel": "#FFFFFF", "card": "#FFFFFF", "text": "#1F2937",
                "muted": "#6B7280", "border": "#E5E7EB", "input": "#FFFFFF", "primary": "#4F7CFF",
                "primary2": "#7C5CFF", "context": "#F9FAFB", "hero": "#EEF4FF",
                "titleBg": "#FFFFFF", "shadow": "0 2px 12px rgba(0,0,0,0.06)",
            },
            "dark": {
                "window": "#111827", "panel": "#172033", "card": "#1F2937", "text": "#E5E7EB",
                "muted": "#A7B0C0", "border": "#374151", "input": "#111827", "primary": "#60A5FA",
                "primary2": "#A78BFA", "context": "#111827", "hero": "#182235",
                "titleBg": "#1F2937", "shadow": "0 2px 12px rgba(0,0,0,0.3)",
            },
            "star": {
                "window": "#0B1026", "panel": "#121A3A", "card": "#172044", "text": "#F8FAFC",
                "muted": "#C7D2FE", "border": "#334155", "input": "#111936", "primary": "#5B7CFF",
                "primary2": "#A66CFF", "context": "#111936", "hero": "#1B2452",
                "titleBg": "#121A3A", "shadow": "0 2px 12px rgba(0,0,0,0.4)",
            },
        }
        p = palettes.get(self.current_theme, palettes["light"])
        self.setStyleSheet(f"""
            QWidget#centralContainer {{
                background: {p['window']};
                border-radius: 16px;
                border: 1px solid {p['border']};
            }}
            QMainWindow, QWidget {{
                background: transparent;
                color: {p['text']};
                font-family: "Inter", -apple-system, "Microsoft YaHei", "Segoe UI", sans-serif;
                font-size: 15px;
            }}
            QWidget#titleBar {{
                background: {p['titleBg']};
                border-radius: 16px 16px 0 0;
                border-bottom: 1px solid {p['border']};
            }}
            QLabel#appTitle {{
                color: {p['text']};
                font-size: 18px;
                font-weight: 700;
            }}
            QLabel#shortcutHint {{
                color: {p['muted']};
                font-size: 12px;
            }}
            QPushButton#themeToggleBtn {{
                background: transparent;
                border: none;
                border-radius: 10px;
                font-size: 18px;
                padding: 4px;
            }}
            QPushButton#themeToggleBtn:hover {{
                background: {p['context']};
            }}
            QPushButton#titleBarBtn {{
                background: transparent;
                border: none;
                border-radius: 10px;
                font-size: 16px;
                color: {p['muted']};
                padding: 4px;
            }}
            QPushButton#titleBarBtn:hover {{
                background: {p['context']};
                color: {p['text']};
            }}
            QPushButton#titleBarCloseBtn {{
                background: transparent;
                border: none;
                border-radius: 10px;
                font-size: 16px;
                color: {p['muted']};
                padding: 4px;
            }}
            QPushButton#titleBarCloseBtn:hover {{
                background: #EF4444;
                color: white;
            }}
            QFrame#titleSeparator {{
                background: {p['border']};
                max-height: 1px;
            }}
            QWidget#leftPanel {{
                background-color: {p['panel']};
                border-radius: 12px;
                padding: 16px;
                border: 1px solid {p['border']};
            }}
            QWidget#contentWidget {{
                background: transparent;
            }}
            QLabel#panelTitle {{
                font-size: 16px;
                font-weight: 700;
                color: {p['text']};
                letter-spacing: 0.3px;
                margin-top: 4px;
                margin-bottom: 6px;
            }}
            QLabel#heroLabel {{
                background: {p['hero']};
                color: {p['text']};
                border: 1px solid {p['border']};
                border-radius: 16px;
                padding: 16px 20px;
                font-size: 16px;
                font-weight: 600;
            }}
            QLabel#suggestionLabel {{
                color: {p['muted']};
                padding: 4px 2px;
                font-size: 14px;
            }}
            QLabel#statusLabel {{
                background: {p['hero']};
                border: 1px solid {p['border']};
                border-radius: 10px;
                padding: 8px 12px;
                font-size: 14px;
                color: {p['primary']};
            }}
            QComboBox#searchCombo {{
                padding: 14px 16px;
                border: 2px solid {p['border']};
                border-radius: 14px;
                background: {p['input']};
                color: {p['text']};
                font-size: 16px;
                font-weight: 500;
                min-height: 30px;
            }}
            QComboBox#searchCombo:focus {{
                border-color: {p['primary']};
                background: white;
            }}
            QComboBox#searchCombo QAbstractItemView {{
                background: {p['card']};
                color: {p['text']};
                border: 1px solid {p['border']};
                border-radius: 10px;
                padding: 4px;
                selection-background-color: {p['hero']};
                selection-color: {p['primary']};
            }}
            QComboBox#searchCombo QAbstractItemView::item {{
                padding: 8px 12px;
                border-radius: 6px;
            }}
            QComboBox#searchCombo QAbstractItemView::item:hover {{
                background: {p['hero']};
            }}
            QComboBox#searchCombo::drop-down {{
                border: none;
                width: 30px;
            }}
            QComboBox#searchCombo::down-arrow {{
                image: none;
                border: none;
            }}
            QLineEdit, QComboBox {{
                padding: 12px 14px;
                border: 1px solid {p['border']};
                border-radius: 10px;
                background: {p['input']};
                color: {p['text']};
                font-size: 15px;
                min-height: 24px;
            }}
            QLineEdit:focus, QComboBox:focus {{ border-color: {p['primary']}; }}
            QPushButton {{
                padding: 12px 18px;
                border-radius: 10px;
                font-weight: 500;
                background: {p['card']};
                border: 1px solid {p['border']};
                color: {p['text']};
                font-size: 14px;
                min-height: 20px;
            }}
            QPushButton:hover {{ border-color: {p['primary']}; color: {p['primary']}; }}
            QPushButton#primaryBtn {{
                background: {p['primary']};
                color: white;
                border: none;
                font-weight: 600;
                min-height: 20px;
            }}
            QPushButton#primaryBtn:hover {{ background: {p['primary2']}; color: white; }}
            QListWidget#reviewList {{
                border: 1px solid {p['border']};
                border-radius: 12px;
                background: {p['card']};
                padding: 4px;
                min-height: 180px;
                color: {p['text']};
                font-size: 15px;
            }}
            QListWidget#reviewList::item {{ padding: 4px 0; }}
            QListWidget#reviewList::item:selected {{
                background: {p['hero']};
                border-radius: 8px;
            }}
            QListWidget {{
                border: 1px solid {p['border']};
                border-radius: 12px;
                background: {p['card']};
                padding: 4px;
                color: {p['text']};
                font-size: 15px;
            }}
            QListWidget::item {{ padding: 4px 0; }}
            QListWidget::item:selected {{ background: {p['hero']}; border-radius: 8px; }}
            QFrame#card {{
                background: {p['card']};
                border: 1px solid {p['border']};
                border-radius: 14px;
                padding: 16px 18px;
            }}
            QLabel#cardTitle {{ 
                font-size: 16px;
                font-weight: 700; 
                color: {p['text']}; 
            }}
            QLabel#cardMeta {{ 
                font-size: 13px; 
                color: {p['muted']}; 
            }}
            QLabel#cardContext {{
                background: {p['context']};
                padding: 10px 14px;
                border-radius: 8px;
                border-left: 4px solid {p['primary']};
                color: {p['text']};
                font-size: 15px;
                line-height: 1.6;
            }}
            QLabel#cardTags {{
                color: {p['primary']};
                background: {p['hero']};
                padding: 4px 12px;
                border-radius: 20px;
                font-size: 13px;
            }}
            QTextEdit {{
                border: 1px solid {p['border']};
                border-radius: 12px;
                background: {p['card']};
                color: {p['text']};
                padding: 12px;
                font-size: 15px;
            }}
            QTabWidget::pane {{
                border: 1px solid {p['border']};
                border-radius: 12px;
                background: {p['card']};
                padding: 10px;
            }}
            QTabBar::tab {{
                padding: 10px 20px;
                border-radius: 8px;
                font-size: 14px;
                font-weight: 500;
                background: transparent;
                color: {p['muted']};
                margin-right: 2px;
            }}
            QTabBar::tab:selected {{
                background: {p['primary']};
                color: white;
            }}
            QTabBar::tab:hover:!selected {{
                background: {p['context']};
                color: {p['text']};
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 6px;
                border-radius: 3px;
            }}
            QScrollBar::handle:vertical {{
                background: {p['border']};
                border-radius: 3px;
                min-height: 40px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {p['muted']};
            }}
            QScrollBar:horizontal {{
                background: transparent;
                height: 6px;
                border-radius: 3px;
            }}
            QScrollBar::handle:horizontal {{
                background: {p['border']};
                border-radius: 3px;
                min-width: 40px;
            }}
            QScrollBar::handle:horizontal:hover {{
                background: {p['muted']};
            }}
        """)
        if self.current_theme == "dark" or self.current_theme == "star":
            self.theme_toggle_btn.setText("☀️")
        else:
            self.theme_toggle_btn.setText("🌙")

    def change_theme(self, index):
        themes = ["light", "dark", "star"]
        self.current_theme = themes[index] if 0 <= index < len(themes) else "light"
        self.is_dark = self.current_theme in ["dark", "star"]
        save_app_state({"theme": self.current_theme})
        self.apply_styles()
        self.statusBar().showMessage("主题已切换")

    def toggle_dark_theme(self):
        themes = ["light", "dark", "star"]
        current_idx = themes.index(self.current_theme) if self.current_theme in themes else 0
        next_idx = (current_idx + 1) % len(themes)
        self.current_theme = themes[next_idx]
        self.is_dark = self.current_theme in ["dark", "star"]
        index_map = {"light": 0, "dark": 1, "star": 2}
        self.theme_combo.setCurrentIndex(index_map[self.current_theme])
        self.apply_styles()
        self.statusBar().showMessage(f"主题已切换至：{self.current_theme}")

    # ---------- 快捷键 ----------
    def setup_shortcuts(self):
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.focus_search)
        QShortcut(QKeySequence("Ctrl+R"), self, activated=lambda: self.build_index(fast_mode=True))
        QShortcut(QKeySequence("Ctrl+E"), self, activated=self.export_results)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=self.clear_search)
        QShortcut(QKeySequence("Ctrl+D"), self, activated=self.toggle_dark_theme)

    def focus_search(self):
        self.search_input.setFocus()
        self.search_input.lineEdit().selectAll()

    # ---------- 其他方法（保持不变） ----------
    def update_hero(self):
        history = load_history()
        review_items = load_review_list()
        level = get_level_name(len(history), len(review_items))
        self.hero_label.setText(
            f"✨ 欢迎回来，继续点亮你的知识星图吧！\n"
            f"今日资料库：{len(self.documents)} 个文件｜搜索记录：{len(history)} 次｜复习项：{len(review_items)} 个｜当前段位：{level}"
        )

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if not urls:
            return
        path = urls[0].toLocalFile()
        if os.path.isdir(path):
            self.folder_edit.setText(path)
            self.current_folder = path
            self.statusBar().showMessage("已通过拖拽设置资料库文件夹，按 Ctrl+R 可快速建索引")
        elif os.path.isfile(path):
            self.add_file_input.setText(path)
            self.add_file_review()

    def browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择课件文件夹")
        if folder:
            self.folder_edit.setText(folder)
            self.current_folder = folder

    def restore_last_state(self):
        state = load_app_state()
        folder = state.get("last_folder", "")
        if folder and os.path.isdir(folder):
            self.current_folder = folder
            self.folder_edit.setText(folder)
            self.statusBar().showMessage("已恢复上次资料库路径，可直接构建索引")
        self.update_hero()

    def build_index(self, fast_mode=True):
        typed_folder = self.folder_edit.text().strip()
        if typed_folder:
            self.current_folder = typed_folder
        if not self.current_folder:
            QMessageBox.warning(self, "提示", "请先选择文件夹")
            return
        if not os.path.isdir(self.current_folder):
            QMessageBox.warning(self, "提示", "资料库路径不是有效文件夹")
            return
        try:
            files = scan_files(self.current_folder)
            if not files:
                QMessageBox.information(self, "提示", "该文件夹下没有支持的课件文件")
                return
            
            self.statusBar().showMessage("正在快速构建索引...")
            QApplication.processEvents()
            
            docs, cached, changed = build_documents_with_cache(
                files, extract_text, generate_tags, fast_mode=True
            )
            self.documents = docs
            self.embedding_status = "running"
            
            self.embedding_label.setVisible(True)
            self.embedding_label.setText("⚡ 快速索引就绪，后台正在解析完整正文...")
            self.statusBar().showMessage(f"快速索引完成！共 {len(docs)} 个文件")
            
            counts = {suffix: sum(1 for d in docs if d.get('suffix') == suffix) for suffix in [".pptx", ".pdf", ".docx", ".txt", ".md"]}
            full_count = sum(1 for d in docs if not d.get("fast_index", False))
            self.stat_label.setText(
                f"📊 文档总数：{len(docs)}\n"
                f"📄 PPT：{counts['.pptx']}  PDF：{counts['.pdf']}  DOCX：{counts['.docx']}\n"
                f"📝 TXT/MD：{counts['.txt'] + counts['.md']}  完整索引：{full_count}"
            )
            self.update_stats()
            self.display_empty_state("✅ 快速索引已完成", "现在可以搜索文件名或快速匹配。后台正在解析完整正文，稍后支持更精准的详细搜索。")
            
            def build_full_index():
                try:
                    full_docs, full_cached, full_changed = build_documents_with_cache(
                        files, extract_text, generate_tags, fast_mode=False
                    )
                    self.documents = full_docs
                    self.embedding_status = "done"
                    QMetaObject.invokeMethod(self, "_on_full_index_complete", 
                        Qt.QueuedConnection,
                        Q_ARG(int, len(full_docs)),
                        Q_ARG(int, full_cached),
                        Q_ARG(int, full_changed)
                    )
                except Exception as e:
                    QMetaObject.invokeMethod(self, "_on_full_index_error", 
                        Qt.QueuedConnection,
                        Q_ARG(str, str(e))
                    )
            
            self.build_thread = threading.Thread(target=build_full_index)
            self.build_thread.daemon = True
            self.build_thread.start()
            
            save_app_state({"last_folder": self.current_folder, "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
            
        except Exception as e:
            QMessageBox.critical(self, "错误", f"构建索引失败：{str(e)}")

    @pyqtSlot(int, int, int)
    def _on_full_index_complete(self, total, cached, changed):
        self.embedding_label.setText(f"✅ 完整索引完成！共 {total} 个文件（缓存 {cached}，更新 {changed}）")
        self.embedding_status = "done"
        self.statusBar().showMessage(f"完整索引完成！共 {total} 个文件")
        counts = {suffix: sum(1 for d in self.documents if d.get('suffix') == suffix) for suffix in [".pptx", ".pdf", ".docx", ".txt", ".md"]}
        full_count = sum(1 for d in self.documents if not d.get("fast_index", False))
        self.stat_label.setText(
            f"📊 文档总数：{len(self.documents)}\n"
            f"📄 PPT：{counts['.pptx']}  PDF：{counts['.pdf']}  DOCX：{counts['.docx']}\n"
            f"📝 TXT/MD：{counts['.txt'] + counts['.md']}  完整索引：{full_count}"
        )
        QTimer.singleShot(5000, lambda: self.embedding_label.setVisible(False))
        self.update_stats()

    @pyqtSlot(str)
    def _on_full_index_error(self, error_msg):
        self.embedding_label.setText(f"⚠️ 完整索引出错：{error_msg}")
        self.embedding_status = "error"
        self.statusBar().showMessage(f"完整索引出错：{error_msg}")

    def do_search(self):
        query = self.search_input.lineEdit().text().strip()
        if not query:
            QMessageBox.warning(self, "提示", "请输入关键词")
            return
        if not self.documents:
            QMessageBox.warning(self, "提示", "请先构建资料库索引")
            return

        self._add_search_history(query)
        self.update_stats()

        file_type = self.file_type_combo.currentText()
        time_filter = self.time_filter_combo.currentText()
        mode = self.match_mode_combo.currentText()
        
        if self.embedding_status == "done":
            results = search_documents(
                self.documents, query, file_type=file_type,
                time_filter=time_filter, mode=mode, search_method="精准匹配"
            )
            self.statusBar().showMessage("使用完整索引进行详细搜索")
        else:
            results = fast_search_documents(self.documents, query, file_type=file_type, limit=20)
            if self.embedding_status == "running":
                self.statusBar().showMessage("⚡ 使用快速索引结果，完整索引后台进行中")
            else:
                self.statusBar().showMessage("使用快速索引进行搜索")
        
        self.results = results
        self.display_results(results, query)

    def clear_search(self):
        self.search_input.lineEdit().clear()
        self.results = []
        self.display_empty_state("🔎 准备开始一次新的检索", "输入课程关键词、公式或章节名，Courseware Copilot 会帮你定位资料来源。")

    def display_empty_state(self, title="📚 还没有资料库", subtitle="选择一个课件文件夹，建立专属学习索引。支持 PPT、PDF、Word、Markdown、TXT。"):
        while self.result_layout.count():
            child = self.result_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
        box = QFrame()
        box.setObjectName("card")
        layout = QVBoxLayout(box)
        title_label = QLabel(title)
        title_label.setObjectName("cardTitle")
        title_label.setAlignment(Qt.AlignCenter)
        subtitle_label = QLabel(subtitle)
        subtitle_label.setObjectName("cardMeta")
        subtitle_label.setAlignment(Qt.AlignCenter)
        subtitle_label.setWordWrap(True)
        layout.addWidget(title_label)
        layout.addWidget(subtitle_label)
        self.result_layout.addWidget(box)

    def display_results(self, results, query):
        while self.result_layout.count():
            child = self.result_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        if not results:
            self.display_empty_state(f"😔 没有找到与「{query}」相关的内容", "可以换一个关键词、切换 OR 模式，或等待完整索引完成后重试。")
            return

        count_label = QLabel(f"找到 {len(results)} 个相关知识来源")
        count_label.setObjectName("cardTitle")
        self.result_layout.addWidget(count_label)

        related_tags = []
        for res in results[:5]:
            for tag in res.get("tags", []):
                if tag and tag not in related_tags:
                    related_tags.append(tag)
        if related_tags:
            self.suggestion_label.setText("💡 相关知识点建议：" + "  ".join([f"#{tag}" for tag in related_tags[:8]]))

        for idx, res in enumerate(results):
            card = QFrame()
            card.setObjectName("card")
            card.setContextMenuPolicy(Qt.CustomContextMenu)
            card.customContextMenuRequested.connect(lambda pos, r=res, c=card: self.show_result_context_menu(r, c.mapToGlobal(pos)))
            layout = QVBoxLayout(card)
            layout.setSpacing(8)

            icon_map = {".pptx": "📊", ".pdf": "📕", ".docx": "📝", ".txt": "📄", ".md": "📘"}
            suffix = res.get('suffix', '')
            title = QLabel(f"{icon_map.get(suffix, '📄')} {res.get('filename', '未知')}")
            title.setObjectName("cardTitle")
            layout.addWidget(title)

            mtime = datetime.fromtimestamp(res.get('mtime', time.time())).strftime("%Y-%m-%d") if res.get('mtime') else "未知"
            search_level = "快速匹配" if res.get('search_level') == "fast" else "精准匹配"
            meta = QLabel(f"📁 {res.get('path', '')}  | 修改: {mtime}  | {search_level}  | 相关度: {int(res.get('score', 0)*100)}%")
            meta.setObjectName("cardMeta")
            layout.addWidget(meta)

            hits = res.get('hits', [])
            if hits:
                clean_text = strip_mark_tags(hits[0].get('context', ''))
                ctx = QLabel(f"命中：{hits[0].get('keyword', '')}\n{clean_text}")
                ctx.setObjectName("cardContext")
                ctx.setWordWrap(True)
                layout.addWidget(ctx)

            tags = res.get('tags', [])[:3]
            if tags:
                tags_label = QLabel("  ".join([f"#{t}" for t in tags]))
                tags_label.setObjectName("cardTags")
                layout.addWidget(tags_label)

            btn_layout = QHBoxLayout()
            btn_open = QPushButton("📂 打开文件")
            btn_open.clicked.connect(lambda checked, p=res.get('path'): self.open_file(p))
            btn_folder = QPushButton("📁 所在目录")
            btn_folder.clicked.connect(lambda checked, p=res.get('path'): self.open_containing_folder(p))
            btn_review = QPushButton("📌 加入复习")
            btn_review.clicked.connect(lambda checked, p=res.get('filename'), path=res.get('path'): 
                                       self.add_result_to_review(path, p))
            btn_questions = QPushButton("🎒 生成题目")
            btn_questions.clicked.connect(lambda checked, r=res: self.generate_questions_from_result(r))
            btn_copy = QPushButton("📋 复制摘要")
            btn_copy.clicked.connect(lambda checked, r=res: self.copy_result_summary(r))
            btn_related = QPushButton("📎 相关文件")
            btn_related.clicked.connect(lambda checked, r=res: self.show_related_files(r))
            btn_layout.addWidget(btn_open)
            btn_layout.addWidget(btn_folder)
            btn_layout.addWidget(btn_review)
            btn_layout.addWidget(btn_questions)
            btn_layout.addWidget(btn_copy)
            btn_layout.addWidget(btn_related)
            btn_layout.addStretch()
            layout.addLayout(btn_layout)

            self.result_layout.addWidget(card)

    def open_file(self, path):
        if path and os.path.exists(path):
            os.startfile(path)
        else:
            QMessageBox.warning(self, "提示", "文件不存在")

    def open_containing_folder(self, path):
        if path and os.path.exists(path):
            os.startfile(str(Path(path).parent))
        else:
            QMessageBox.warning(self, "提示", "文件不存在")

    def copy_result_summary(self, result):
        hit = (result.get("hits") or [{}])[0]
        summary = (
            f"{result.get('filename', '未知文件')}\n"
            f"路径：{result.get('path', '')}\n"
            f"命中：{hit.get('keyword', '')}\n"
            f"摘要：{strip_mark_tags(hit.get('context', ''))}"
        )
        QApplication.clipboard().setText(summary)
        self.statusBar().showMessage("已复制结果摘要")

    def generate_questions_from_result(self, result):
        topic = Path(result.get("filename", "知识点")).stem
        questions = generate_review_questions(topic, [result])
        display_text = f"📖 根据《{result.get('filename', '')}》生成的复习题：\n\n" + "\n".join(questions)
        self.review_questions_text.setText(display_text)
        self.display_tab_widget.setCurrentIndex(0)
        if self.embedding_status == "running":
            self.statusBar().showMessage("已生成复习题（基于当前索引，完整索引完成后可查看更多上下文）")
        else:
            self.statusBar().showMessage("已根据搜索结果生成复习题")

    def show_related_files(self, result):
        if not self.documents:
            QMessageBox.warning(self, "提示", "请先构建资料库索引")
            return
        dialog = RelatedFilesDialog(self, result, self.documents, f"相关文件 - {result.get('filename', '未知')}")
        dialog.exec_()

    def show_result_context_menu(self, result, global_pos):
        menu = QMenu(self)
        menu.addAction("打开文件", lambda: self.open_file(result.get("path")))
        menu.addAction("打开所在目录", lambda: self.open_containing_folder(result.get("path")))
        menu.addAction("复制文件路径", lambda: QApplication.clipboard().setText(result.get("path", "")))
        menu.addAction("复制命中摘要", lambda: self.copy_result_summary(result))
        menu.addAction("加入复习台", lambda: self.add_result_to_review(result.get("path"), result.get("filename")))
        menu.addAction("生成复习题", lambda: self.generate_questions_from_result(result))
        menu.addAction("查看相关文件", lambda: self.show_related_files(result))
        menu.exec_(global_pos)

    def show_review_context_menu(self, pos):
        item = self.review_list_widget.itemAt(pos)
        if not item:
            return
        data = item.data(Qt.UserRole) or {}
        menu = QMenu(self)
        if data.get("type") == "file":
            menu.addAction("打开文件", lambda: self.open_file(data.get("content")))
            menu.addAction("打开所在目录", lambda: self.open_containing_folder(data.get("content")))
            menu.addAction("复制路径", lambda: QApplication.clipboard().setText(data.get("content", "")))
        else:
            menu.addAction("复制知识点", lambda: QApplication.clipboard().setText(data.get("content", "")))
            menu.addAction("填入搜索框", lambda: self.search_input.lineEdit().setText(data.get("content", "")))
        menu.addAction("生成复习补给包", self.generate_questions_for_selected)
        menu.addAction("从复习台移除", self.remove_selected_review)
        menu.exec_(self.review_list_widget.mapToGlobal(pos))

    def export_results(self):
        if not self.results:
            QMessageBox.information(self, "提示", "暂无可导出的搜索结果")
            return
        default_name = BASE_DIR / f"search_results_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        file_path, _ = QFileDialog.getSaveFileName(self, "导出搜索结果", str(default_name), "Markdown 文件 (*.md);;文本文件 (*.txt)")
        if not file_path:
            return
        lines = ["# Courseware Copilot 搜索结果", "", f"导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", ""]
        for index, result in enumerate(self.results, start=1):
            lines.append(f"## {index}. {result.get('filename', '未知文件')}")
            lines.append(f"- 路径：{result.get('path', '')}")
            lines.append(f"- 类型：{result.get('suffix', '')}")
            lines.append(f"- 匹配度：{int(result.get('score', 0) * 100)}%")
            tags = result.get('tags', [])
            if tags:
                lines.append(f"- 标签：{', '.join(tags)}")
            for hit in result.get('hits', [])[:3]:
                context = str(hit.get('context', '')).replace('<mark>', '**').replace('</mark>', '**')
                lines.append(f"- 命中：第 {hit.get('page', 1)} 页，{context}")
            lines.append("")
        Path(file_path).write_text("\n".join(lines), encoding="utf-8")
        QMessageBox.information(self, "成功", f"结果已导出到：\n{file_path}")

    def add_result_to_review(self, path, filename):
        status = add_review_item("file", path, filename)
        if status == "added":
            self.refresh_review_list()
            self.update_stats()
            self.statusBar().showMessage("已加入复习清单")
        elif status == "exists":
            QMessageBox.information(self, "提示", "已在清单中")
        else:
            QMessageBox.warning(self, "错误", "加入失败")

    # ========== 复习台核心功能 ==========
    def add_keyword_review(self):
        content = self.add_kw_input.text().strip()
        if not content:
            QMessageBox.warning(self, "提示", "请输入知识点")
            return
        status = add_review_item("keyword", content, content)
        if status == "added":
            self.add_kw_input.clear()
            self.refresh_review_list()
            self.update_stats()
            self.statusBar().showMessage("知识点已加入复习台")
        elif status == "exists":
            QMessageBox.information(self, "提示", "该知识点已存在")
        else:
            QMessageBox.warning(self, "错误", "添加失败")

    def add_file_review(self):
        content = self.add_file_input.text().strip()
        if not content or not os.path.exists(content):
            QMessageBox.warning(self, "提示", "请输入有效的文件路径")
            return
        status = add_review_item("file", content, Path(content).name)
        if status == "added":
            self.add_file_input.clear()
            self.refresh_review_list()
            self.update_stats()
            self.statusBar().showMessage("文件已锚定到复习台")
        elif status == "exists":
            QMessageBox.information(self, "提示", "该文件已存在")
        else:
            QMessageBox.warning(self, "错误", "添加失败")

    def remove_selected_review(self):
        current = self.review_list_widget.currentRow()
        if current < 0:
            QMessageBox.warning(self, "提示", "请先选中一个复习项")
            return
        if remove_review_item(current):
            self.refresh_review_list()
            self.update_stats()
            self.review_questions_text.clear()

    def on_review_item_clicked(self, item):
        data = item.data(Qt.UserRole)
        if not data:
            return
        
        if data.get("type") == "keyword":
            topic = data.get("content")
            if topic in self.review_cache:
                self.review_questions_text.setText(self.review_cache[topic])
            else:
                self.review_questions_text.setText("点击「生成补给包」生成复习题")
            self.display_related_files_for_topic(topic)
            
        elif data.get("type") == "file":
            path = data.get("content", "")
            filename = data.get("filename", Path(path).name)
            related_doc = next((doc for doc in self.documents if doc.get("path") == path), None)
            if related_doc:
                tags = "、".join(related_doc.get("tags", [])[:5]) or "暂无"
                text_preview = (related_doc.get("text", "") or "")[:300].strip()
                self.review_questions_text.setText(
                    f"📄 文件复习卡：{filename}\n\n"
                    f"路径：{path}\n"
                    f"标签：{tags}\n\n"
                    f"内容预览：\n{text_preview or '当前为快速索引，若需正文预览请点击「完整重建索引」。'}"
                )
                self.display_tab_widget.setCurrentIndex(0)
            else:
                self.review_questions_text.setText(f"📄 文件复习卡：{filename}\n\n路径：{path}\n\n提示：构建资料库索引后可显示标签和内容预览。")
                self.display_tab_widget.setCurrentIndex(0)

    def display_related_files_for_topic(self, topic):
        self.related_files_list.clear()
        if not self.documents:
            self.related_files_list.addItem("⚠️ 请先构建资料库索引")
            return
        results = search_documents(self.documents, topic, mode="OR")
        if not results:
            self.related_files_list.addItem(f"未找到与「{topic}」相关的文件")
            if self.embedding_status == "running":
                self.related_files_list.addItem("💡 完整索引正在后台构建，完成后可能找到更多相关文件。")
            return
        for res in results[:10]:
            filename = res.get("filename", "未知文件")
            path = res.get("path", "")
            score = int(res.get("score", 0) * 100)
            tags = ", ".join(res.get("tags", [])[:2])
            item_text = f"📄 {filename}  (匹配度: {score}%)"
            if tags:
                item_text += f"  [标签: {tags}]"
            item = QListWidgetItem(item_text)
            item.setData(Qt.UserRole, path)
            self.related_files_list.addItem(item)
        self.display_tab_widget.setCurrentIndex(1)
        if self.embedding_status == "running":
            self.statusBar().showMessage(f"找到 {len(results)} 个相关文件（基于快速索引，完整索引后台进行中）")
        else:
            self.statusBar().showMessage(f"找到 {len(results)} 个与「{topic}」相关的文件")

    def on_related_file_double_clicked(self, item):
        path = item.data(Qt.UserRole)
        if path and os.path.exists(path):
            os.startfile(path)
        else:
            QMessageBox.warning(self, "提示", "文件不存在")

    def on_review_item_double_clicked(self, item):
        data = item.data(Qt.UserRole)
        if not data:
            return
        if data.get("type") == "file":
            path = data.get("content", "")
            self.open_file(path)
        else:
            content = data.get("content", "")
            if content:
                self.search_input.lineEdit().setText(content)
                self.search_input.setFocus()
                self.do_search()
                self.statusBar().showMessage(f"已搜索：{content}")

    def generate_questions_for_selected(self):
        current = self.review_list_widget.currentRow()
        if current < 0:
            QMessageBox.warning(self, "提示", "请先在左侧复习列表选中一个知识点")
            return
        item_data = self.review_list_widget.item(current).data(Qt.UserRole)
        if not item_data:
            QMessageBox.warning(self, "提示", "复习项无效")
            return

        if item_data.get("type") == "keyword":
            topic = item_data.get("content")
        else:
            topic = item_data.get("filename") or Path(item_data.get("content", "")).stem
        
        self.statusBar().showMessage("正在生成复习题...")
        QApplication.processEvents()

        results = search_documents(self.documents, topic, mode="OR") if self.documents else []
        questions = generate_review_questions(topic, results)
        
        display_text = f"📖 关于「{topic}」的复习题：\n\n" + "\n".join(questions)
        self.review_questions_text.setText(display_text)
        self.review_cache[topic] = display_text
        self.display_tab_widget.setCurrentIndex(0)
        if self.embedding_status == "running":
            self.statusBar().showMessage("复习题生成完成（基于当前索引，完整索引完成后可获取更多上下文）")
        else:
            self.statusBar().showMessage("复习题生成完成")
        self.review_questions_text.setFocus()

    # ================== 复习台列表 ==================
    def refresh_review_list(self):
        self.review_list_widget.clear()
        items = load_review_list()
        for idx, data in enumerate(items):
            item = QListWidgetItem()
            item.setData(Qt.UserRole, data)

            widget = QWidget()
            layout = QHBoxLayout(widget)
            layout.setContentsMargins(8, 6, 8, 6)
            layout.setSpacing(10)

            if data.get("type") == "keyword":
                label = QLabel(f"📌 {data.get('content')}")
                label.setStyleSheet("font-weight: 500; color: inherit; font-size: 15px;")
                layout.addWidget(label)
            else:
                file_path = data.get("content", "")
                filename = data.get("filename", Path(file_path).name)
                suffix = Path(filename).suffix.lower() if filename else ""

                type_info = get_file_type_badge(suffix)
                bg_color = type_info["bg"]
                label_text = type_info["label"]
                emoji = type_info["emoji"]

                tag_label = QLabel(label_text)
                tag_label.setStyleSheet(f"""
                    background-color: {bg_color};
                    color: white;
                    border-radius: 4px;
                    padding: 2px 10px;
                    font-weight: 700;
                    font-size: 12px;
                """)
                tag_label.setFixedHeight(26)
                tag_label.setAlignment(Qt.AlignCenter)
                layout.addWidget(tag_label)

                name_label = QLabel(f"{emoji} {filename}")
                name_label.setStyleSheet("font-weight: 400; color: inherit; font-size: 15px;")
                name_label.setWordWrap(False)
                layout.addWidget(name_label)

            layout.addStretch()
            
            self.review_list_widget.addItem(item)
            self.review_list_widget.setItemWidget(item, widget)
            item.setSizeHint(QSize(0, 40))

    # ========== 统计、段位、排行榜 ==========
    def update_stats(self):
        review_items = load_review_list()
        history = load_history()
        search_count = len(history)
        review_count = len(review_items)
        docs_count = len(self.documents)

        level = get_level_name(search_count, review_count)
        self.level_label.setText(f"🏅 段位：{level}")

        achievements = get_achievements(search_count, review_count, docs_count, self.agent_used)
        self.achievement_label.setText("🎯 " + "  ".join(achievements) if achievements else "🎯 继续努力获取成就")

        leaderboard = load_leaderboard()
        username = "本地同学"
        points = search_count + review_count * 2 + min(docs_count, 20)
        if username in leaderboard:
            old = leaderboard[username]
            if points > old.get("points", 0):
                leaderboard[username] = {
                    "search_count": max(search_count, old.get("search_count", 0)),
                    "review_count": max(review_count, old.get("review_count", 0)),
                    "docs_count": max(docs_count, old.get("docs_count", 0)),
                    "points": points,
                    "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
        else:
            leaderboard[username] = {
                "search_count": search_count,
                "review_count": review_count,
                "docs_count": docs_count,
                "points": points,
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
        save_leaderboard(leaderboard)

        ranking = sorted(leaderboard.items(), key=lambda x: x[1].get("points", 0), reverse=True)[:3]
        if ranking:
            rank_text = "🏆 排行榜：\n" + "\n".join([f"  {i+1}. {name} ({data.get('points', 0)}分)" for i, (name, data) in enumerate(ranking)])
            self.rank_label.setText(rank_text)
        else:
            self.rank_label.setText("🏆 排行榜：暂无数据")

        if history:
            self.history_label.setText("📜 最近搜索：" + " → ".join(history[:3]))
        else:
            self.history_label.setText("📜 学习轨迹：暂无")
        self.update_hero()


class HSeparator(QFrame):
    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.HLine)
        self.setFrameShadow(QFrame.Sunken)
        self.setStyleSheet("background-color: #E5E7EB; max-height: 1px; margin: 8px 0;")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    window = CoursewareApp()
    window.show()
    sys.exit(app.exec_())