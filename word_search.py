import difflib
import json
import os
import sys
import tkinter as tk
from tkinter import ttk, messagebox

if getattr(sys, 'frozen', False):
    BASE_DIR = sys._MEIPASS
    USER_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    USER_DIR = BASE_DIR

DATA_DIR = os.path.join(BASE_DIR, "data")
CONFIG_FILE = os.path.join(USER_DIR, "config.json")
FAVORITES_FILE = os.path.join(USER_DIR, "favorites.json")

DATA_FILES = [
    "01_prompt_commands.json",
    "02_tech_terms.json",
    "03_domain_terms.json",
    "04_role_templates.json",
]

def _ngram(text, n=2):
    """中文滑动窗口分词，返回n-gram集合"""
    text = text.replace(" ", "")
    if len(text) < n:
        return {text}
    return {text[i:i+n] for i in range(len(text) - n + 1)}

def _ngrams(text):
    """同时返回bigram和trigram"""
    return _ngram(text, 2) | _ngram(text, 3)

class DataManager:
    def __init__(self):
        self.entries = []
        self._load()

    def _load(self):
        self.entries = []
        for fname in DATA_FILES:
            fpath = os.path.join(DATA_DIR, fname)
            if os.path.exists(fpath):
                with open(fpath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.entries.extend(data)
        for i, entry in enumerate(self.entries):
            entry["_idx"] = i

    def get_categories(self):
        """返回分类树结构 {category: [subcategory, ...]}"""
        tree = {}
        for e in self.entries:
            cat = e.get("category", "未分类")
            sub = e.get("subcategory", "通用")
            tree.setdefault(cat, set()).add(sub)
        return {k: sorted(v) for k, v in tree.items()}

    def get_by_category(self, category, subcategory=None):
        if subcategory:
            return [e for e in self.entries
                    if e.get("category") == category and e.get("subcategory") == subcategory]
        return [e for e in self.entries if e.get("category") == category]

    def get_by_id(self, entry_id):
        for e in self.entries:
            if e.get("id") == entry_id:
                return e
        return None

class SearchEngine:
    def search(self, query, entries):
        if not query.strip():
            return entries
        q_lower = query.lower().strip()
        q_ngrams = _ngrams(q_lower)
        scored = []
        for e in entries:
            score = self._score(q_lower, q_ngrams, e)
            if score >= 20:
                scored.append((score, e))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [e for _, e in scored]

    def debug_search(self, query, entries, top_n=5):
        """调试搜索，返回 (entry, score) 列表"""
        if not query.strip():
            return [(e, 0) for e in entries[:top_n]]
        q_lower = query.lower().strip()
        q_ngrams = _ngrams(q_lower)
        scored = [(self._score(q_lower, q_ngrams, e), e) for e in entries]
        scored.sort(key=lambda x: x[0], reverse=True)
        return [(e, s) for s, e in scored[:top_n]]

    def _score(self, q, q_ngrams, entry):
        score = 0
        keyword = entry.get("keyword", "").lower()
        aliases = [a.lower() for a in entry.get("aliases", [])]
        tags = [t.lower() for t in entry.get("tags", [])]
        definition = entry.get("definition", "").lower()
        usage = entry.get("usage", "").lower()
        example = entry.get("example", "").lower()

        # L1: 精确匹配keyword——最高优先级，不可被超越
        if q == keyword:
            score += 500
        # L2: 精确匹配别名
        for a in aliases:
            if q == a:
                score += 400
                break
        # L3: keyword包含查询词
        if q in keyword and q != keyword:
            score += 80
        # L4: 精确匹配标签
        for t in tags:
            if q == t:
                score += 60
                break
        # L5: 别名包含查询词
        for a in aliases:
            if q in a and q != a:
                score += 50
                break

        # L6: 模糊匹配keyword
        ratio_kw = difflib.SequenceMatcher(None, q, keyword).ratio()
        if ratio_kw > 0.7:
            score += 60
        elif ratio_kw > 0.4:
            score += 15

        # L7: 查询词出现在各字段
        if q in definition:
            score += 50
        if q in usage:
            score += 40
        if q in example:
            score += 35

        # L8: 别名模糊匹配
        for a in aliases:
            if difflib.SequenceMatcher(None, q, a).ratio() > 0.7:
                score += 45
                break

        # L9: ngram与标签交集（短词容易命中多个标签，降低权重）
        tag_match_count = len(q_ngrams & set(tags))
        score += tag_match_count * 15

        # L10: ngram与定义/用法交集（长文本优势已被L1/L2压制）
        def_words = _ngrams(definition)
        usage_words = _ngrams(usage)
        def_overlap = len(q_ngrams & def_words)
        usage_overlap = len(q_ngrams & usage_words)
        if q != keyword:
            score += def_overlap * 5
            score += usage_overlap * 3

        return score

class FavoritesManager:
    def __init__(self):
        self.favorites = set()
        self._load()

    def _load(self):
        if os.path.exists(FAVORITES_FILE):
            with open(FAVORITES_FILE, "r", encoding="utf-8") as f:
                self.favorites = set(json.load(f))
        else:
            self.favorites = set()

    def save(self):
        with open(FAVORITES_FILE, "w", encoding="utf-8") as f:
            json.dump(sorted(self.favorites), f, ensure_ascii=False)

    def toggle(self, entry_id):
        if entry_id in self.favorites:
            self.favorites.discard(entry_id)
            self.save()
            return False
        else:
            self.favorites.add(entry_id)
            self.save()
            return True

    def is_fav(self, entry_id):
        return entry_id in self.favorites

class WordSearchGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("AI词库检索工具 v1.0")
        self.root.geometry(self._load_geometry())

        self.dm = DataManager()
        self.se = SearchEngine()
        self.fm = FavoritesManager()

        self._current_entries = list(self.dm.entries)
        self._selected_entry = None
        self._build_ui()
        self._populate_tree()
        self._show_all()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _load_geometry(self):
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f)
                return cfg.get("geometry", "950x650")
        return "950x650"

    def _save_geometry(self):
        cfg = {"geometry": self.root.geometry()}
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f)

    def _on_close(self):
        self._save_geometry()
        self.root.destroy()

    def _build_ui(self):
        # --- 主PanedWindow：左右分割 ---
        main_pw = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main_pw.pack(fill=tk.BOTH, expand=True)

        # 左侧：分类树
        left_frame = ttk.Frame(main_pw, width=200)
        main_pw.add(left_frame, weight=0)

        ttk.Label(left_frame, text="分类浏览", font=("", 10, "bold")).pack(anchor=tk.W, padx=5, pady=(5, 2))
        self.tree = ttk.Treeview(left_frame, show="tree", selectmode="browse")
        self.tree.pack(fill=tk.BOTH, expand=True, padx=5, pady=(0, 5))
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        # 右侧：搜索+结果+详情
        right_frame = ttk.Frame(main_pw)
        main_pw.add(right_frame, weight=1)

        # 搜索栏
        search_frame = ttk.Frame(right_frame)
        search_frame.pack(fill=tk.X, padx=5, pady=(5, 2))
        ttk.Label(search_frame, text="搜索:", font=("", 10)).pack(side=tk.LEFT)
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(search_frame, textvariable=self.search_var, font=("", 11))
        self.search_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(5, 5))
        self.search_entry.bind("<KeyRelease>", self._on_search_key)
        ttk.Button(search_frame, text="清空", command=self._clear_search, width=6).pack(side=tk.RIGHT)

        # 右侧上下分割
        r_pw = ttk.PanedWindow(right_frame, orient=tk.VERTICAL)
        r_pw.pack(fill=tk.BOTH, expand=True, padx=5, pady=2)

        # 结果列表
        result_frame = ttk.Frame(r_pw)
        r_pw.add(result_frame, weight=55)

        self.result_listbox = tk.Listbox(result_frame, font=("Microsoft YaHei", 10), selectmode=tk.SINGLE)
        scrollbar_y = ttk.Scrollbar(result_frame, orient=tk.VERTICAL, command=self.result_listbox.yview)
        self.result_listbox.configure(yscrollcommand=scrollbar_y.set)
        self.result_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar_y.pack(side=tk.RIGHT, fill=tk.Y)
        self.result_listbox.bind("<<ListboxSelect>>", self._on_result_select)
        self.result_listbox.bind("<Up>", lambda e: self._navigate_result(-1))
        self.result_listbox.bind("<Down>", lambda e: self._navigate_result(1))

        # 详情面板
        detail_frame = ttk.Frame(r_pw)
        r_pw.add(detail_frame, weight=45)

        self.detail_text = tk.Text(detail_frame, font=("Microsoft YaHei", 10), wrap=tk.WORD, state=tk.DISABLED)
        detail_scroll = ttk.Scrollbar(detail_frame, orient=tk.VERTICAL, command=self.detail_text.yview)
        self.detail_text.configure(yscrollcommand=detail_scroll.set)
        self.detail_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        detail_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        # 复制按钮栏
        btn_frame = ttk.Frame(detail_frame)
        btn_frame.pack(fill=tk.X, pady=(3, 0))
        ttk.Button(btn_frame, text="复制关键词", command=self._copy_keyword).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="复制示例", command=self._copy_example).pack(side=tk.LEFT, padx=2)
        self.fav_btn = ttk.Button(btn_frame, text="☆ 收藏", command=self._toggle_favorite)
        self.fav_btn.pack(side=tk.RIGHT, padx=2)

        # 底部状态栏
        self.status_var = tk.StringVar(value="就绪")
        status_bar = ttk.Label(self.root, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W, font=("", 9))
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)

    def _populate_tree(self):
        cat_tree = self.dm.get_categories()
        all_node = self.tree.insert("", tk.END, text="全部词条 (共{}条)".format(len(self.dm.entries)), open=True)
        self.tree.item(all_node, tags=("__all__",))
        for cat, subs in cat_tree.items():
            cat_count = len(self.dm.get_by_category(cat))
            cat_node = self.tree.insert("", tk.END, text=f"{cat} ({cat_count})", open=False)
            self.tree.item(cat_node, tags=(cat,))
            for sub in subs:
                sub_count = len(self.dm.get_by_category(cat, sub))
                sub_node = self.tree.insert(cat_node, tk.END, text=f"{sub} ({sub_count})")
                self.tree.item(sub_node, tags=(f"{cat}|{sub}",))
        fav_count = len(self.fm.favorites)
        fav_node = self.tree.insert("", tk.END, text=f"收藏夹 ({fav_count})")
        self.tree.item(fav_node, tags=("__fav__",))

    def _show_all(self):
        self._current_entries = list(self.dm.entries)
        self._refresh_list()

    def _refresh_list(self):
        self.result_listbox.delete(0, tk.END)
        for e in self._current_entries:
            text = f"◆ {e['keyword']}  [{e.get('subcategory', '')}]"
            self.result_listbox.insert(tk.END, text)
        count = len(self._current_entries)
        self.status_var.set(f"共 {count} 条结果")

    def _on_search_key(self, event=None):
        query = self.search_var.get()
        if not query.strip():
            self._current_entries = list(self.dm.entries)
        else:
            self._current_entries = self.se.search(query, self.dm.entries)
        self._refresh_list()
        if self._current_entries:
            self.result_listbox.selection_set(0)
            self._show_detail(self._current_entries[0])

    def _clear_search(self):
        self.search_var.set("")
        self._current_entries = list(self.dm.entries)
        self._refresh_list()

    def _on_tree_select(self, event=None):
        sel = self.tree.selection()
        if not sel:
            return
        item = sel[0]
        tags = self.tree.item(item, "tags")
        if not tags:
            return
        tag = tags[0]
        self.search_var.set("")
        if tag == "__all__":
            self._current_entries = list(self.dm.entries)
        elif tag == "__fav__":
            fav_entries = []
            for eid in self.fm.favorites:
                entry = self.dm.get_by_id(eid)
                if entry:
                    fav_entries.append(entry)
            self._current_entries = fav_entries
        elif "|" in tag:
            cat, sub = tag.split("|", 1)
            self._current_entries = self.dm.get_by_category(cat, sub)
        else:
            self._current_entries = self.dm.get_by_category(tag)
        self._refresh_list()

    def _on_result_select(self, event=None):
        sel = self.result_listbox.curselection()
        if sel:
            idx = sel[0]
            self._show_detail(self._current_entries[idx])

    def _navigate_result(self, direction):
        sel = self.result_listbox.curselection()
        if not sel:
            return
        new_idx = sel[0] + direction
        if 0 <= new_idx < self.result_listbox.size():
            self.result_listbox.selection_clear(0, tk.END)
            self.result_listbox.selection_set(new_idx)
            self.result_listbox.see(new_idx)
            self._show_detail(self._current_entries[new_idx])

    def _show_detail(self, entry):
        self._selected_entry = entry
        self.detail_text.configure(state=tk.NORMAL)
        self.detail_text.delete("1.0", tk.END)

        bold_tag = "bold"
        self.detail_text.tag_configure(bold_tag, font=("Microsoft YaHei", 10, "bold"))
        gray_tag = "gray"
        self.detail_text.tag_configure(gray_tag, foreground="gray")

        def _add(label, value, tag_name=None):
            self.detail_text.insert(tk.END, f"{label}: ", bold_tag)
            self.detail_text.insert(tk.END, f"{value}\n", tag_name or ())

        _add("关键词", entry.get("keyword", ""))
        _add("分类", f"{entry.get('category', '')} > {entry.get('subcategory', '')}", gray_tag)
        _add("定义", entry.get("definition", ""))
        _add("用法", entry.get("usage", ""))
        _add("示例", entry.get("example", ""), gray_tag)
        tags = entry.get("tags", [])
        _add("标签", "  ".join(f"#{t}" for t in tags), gray_tag)
        aliases = entry.get("aliases", [])
        _add("别名", "  ".join(aliases), gray_tag)

        self.detail_text.configure(state=tk.DISABLED)

        eid = entry.get("id", "")
        if self.fm.is_fav(eid):
            self.fav_btn.configure(text="★ 已收藏")
        else:
            self.fav_btn.configure(text="☆ 收藏")

    def _copy_keyword(self):
        if self._selected_entry:
            kw = self._selected_entry.get("keyword", "")
            self.root.clipboard_clear()
            self.root.clipboard_append(kw)
            self.status_var.set(f"已复制关键词: {kw}")

    def _copy_example(self):
        if self._selected_entry:
            ex = self._selected_entry.get("example", "")
            if ex:
                self.root.clipboard_clear()
                self.root.clipboard_append(ex)
                self.status_var.set(f"已复制示例: {ex[:50]}...")
            else:
                self.status_var.set("该词条没有示例")

    def _toggle_favorite(self):
        if not self._selected_entry:
            return
        eid = self._selected_entry.get("id", "")
        is_now_fav = self.fm.toggle(eid)
        if is_now_fav:
            self.fav_btn.configure(text="★ 已收藏")
            self.status_var.set(f"已收藏: {self._selected_entry.get('keyword', '')}")
        else:
            self.fav_btn.configure(text="☆ 收藏")
            self.status_var.set(f"已取消收藏: {self._selected_entry.get('keyword', '')}")
        self._refresh_tree_fav_count()

    def _refresh_tree_fav_count(self):
        for child in self.tree.get_children(""):
            tags = self.tree.item(child, "tags")
            if tags and tags[0] == "__fav__":
                self.tree.item(child, text=f"收藏夹 ({len(self.fm.favorites)})")
                break

def main():
    root = tk.Tk()
    app = WordSearchGUI(root)
    root.mainloop()

if __name__ == "__main__":
    main()
