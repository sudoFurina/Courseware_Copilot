# search_engine.py
# 纯关键词检索引擎，无任何 AI/深度学习依赖

import html
import json
import re
import time
import os
from collections import Counter
from pathlib import Path

# 注意：不再导入 sentence_transformers, torch, numpy

BASE_DIR = Path(__file__).resolve().parent
CACHE_FILE = BASE_DIR / "index_cache.json"

SUPPORTED_TYPES = [".pptx", ".pdf", ".docx", ".txt", ".md"]
SUPPORTED_SUFFIXES = set(SUPPORTED_TYPES)
FULL_TEXT_TYPES = {".txt", ".md"}

# 索引构建参数
MAX_PARSE_FILES_PER_RUN = 8
MAX_EXTRACT_SECONDS = 18
MAX_FAST_TEXT_CHARS = 2000

# 跳过的目录
SKIP_DIRS = {
    ".venv", "venv", "__pycache__", ".git", ".idea", ".vscode",
    "node_modules", "site-packages", "旧版第三部分文件", "backup", "备份",
}

# 停用词（用于标签生成）
STOP_WORDS = {
    "的", "了", "和", "是", "在", "有", "与", "也", "中", "可以",
    "一个", "一种", "我们", "以及", "the", "and", "for",
}


def split_keywords(query):
    """将查询字符串分割为关键词列表"""
    parts = re.split(r"[\s,，;；、]+", query or "")
    return [kw.strip() for kw in parts if kw.strip()]


def scan_files(folder):
    """扫描文件夹，返回支持的文件的绝对路径列表"""
    folder_path = Path(folder)
    if not folder_path.exists():
        return []
    files = []
    for root, dirs, filenames in os.walk(folder_path):
        # 跳过黑名单目录
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for filename in filenames:
            path = Path(root) / filename
            if path.suffix.lower() in SUPPORTED_SUFFIXES:
                files.append(str(path.resolve()))
    return sorted(files)


# -------- 缓存管理 --------
def load_index_cache():
    if not CACHE_FILE.exists():
        return {}
    try:
        with open(CACHE_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def save_index_cache(cache):
    with open(CACHE_FILE, 'w', encoding='utf-8') as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


def get_file_signature(path):
    path = Path(path).resolve()
    stat = path.stat()
    return {
        "path": str(path),
        "mtime": stat.st_mtime,
        "size": stat.st_size,
    }


# -------- 文档构建（无 embedding） --------
def _make_fast_document(path, generate_tags_func=None):
    """快速索引文档：只抽取少量文本用于快速匹配"""
    path = Path(path).resolve()
    suffix = path.suffix.lower()
    text = ""
    if suffix in FULL_TEXT_TYPES:
        try:
            text = path.read_text(encoding='utf-8', errors='ignore')[:MAX_FAST_TEXT_CHARS]
        except:
            text = f"{path.stem} 纯文本文件"
    else:
        # 对于二进制文件，只用文件名生成简略文本
        text = f"{path.stem} {suffix.upper().replace('.', '')} 课件文件"
    
    tags_func = generate_tags_func or generate_tags
    return {
        "filename": path.name,
        "path": str(path),
        "suffix": suffix,
        "mtime": path.stat().st_mtime,
        "pages": [{"page": 1, "text": text}],
        "text": text,
        "tags": tags_func(text),
        "fast_index": True,
    }


def _make_document(path, pages, generate_tags_func=None):
    """完整文档构建（无 embedding）"""
    path = Path(path).resolve()
    full_text = "\n".join(page.get("text", "") for page in pages)
    tags_func = generate_tags_func or generate_tags
    return {
        "filename": path.name,
        "path": str(path),
        "suffix": path.suffix.lower(),
        "mtime": path.stat().st_mtime,
        "pages": pages,
        "text": full_text,
        "tags": tags_func(full_text),
        "fast_index": False,
    }


def build_documents_with_cache(files, extract_func, generate_tags_func=None, fast_mode=True):
    """
    带缓存的文档构建
    - fast_mode=True: 快速构建（只取少量文本），适合首次加载
    - fast_mode=False: 完整抽取所有页面文本（无 embedding）
    """
    cache = load_index_cache()
    new_cache = {}
    documents = []
    cached_count = 0
    changed_count = 0
    start_time = time.time()

    for file_path in files:
        path = Path(file_path).resolve()
        signature = get_file_signature(path)
        cache_key = signature["path"]
        cache_item = cache.get(cache_key, {})

        document = cache_item.get("document")
        is_valid_cache = False

        # 检查缓存是否有效
        if cache_item.get("signature") == signature and document is not None:
            if fast_mode:
                # 快速模式：只要缓存存在即可
                is_valid_cache = True
            else:
                # 完整模式：需要确保不是 fast_index，并且有 pages 内容
                if not document.get("fast_index", False) and document.get("pages"):
                    is_valid_cache = True

        if is_valid_cache:
            cached_count += 1
        else:
            # 需要重新构建
            timed_out = time.time() - start_time > MAX_EXTRACT_SECONDS
            parse_limited = changed_count >= MAX_PARSE_FILES_PER_RUN

            if fast_mode or (path.suffix.lower() not in FULL_TEXT_TYPES and (timed_out or parse_limited)):
                document = _make_fast_document(path, generate_tags_func)
            else:
                try:
                    pages = extract_func(path)
                    document = _make_document(path, pages, generate_tags_func)
                except Exception:
                    # 抽取失败则回退到快速模式
                    document = _make_fast_document(path, generate_tags_func)
            changed_count += 1

        documents.append(document)
        new_cache[cache_key] = {
            "signature": signature,
            "document": document,
        }

    save_index_cache(new_cache)
    return documents, cached_count, changed_count


def build_documents(files, extract_func):
    """一次性构建（不使用缓存）"""
    documents = []
    for file_path in files:
        path = Path(file_path).resolve()
        pages = extract_func(path)
        documents.append(_make_document(path, pages))
    return documents


# -------- 搜索核心（仅关键词匹配） --------
def search_documents(documents, query, file_type="全部", time_filter="全部", mode="OR", search_method=None):
    """
    基于关键词的精准匹配搜索
    - search_method 参数被忽略，保留仅为兼容旧调用
    """
    keywords = split_keywords(query)
    if not keywords:
        return []

    lowered_keywords = [kw.lower() for kw in keywords]

    results = []

    for document in documents:
        # 文件类型过滤
        if file_type != "全部" and document.get("suffix") != file_type:
            continue
        # 时间过滤
        if not match_time_filter(document.get("mtime", 0), time_filter):
            continue

        text = document.get("text", "") or ""
        filename = document.get("filename", "") or ""
        searchable_text = f"{filename}\n{text}"
        lowered_text = searchable_text.lower()
        # 根据匹配模式检查
        if mode == "AND":
            if not all(kw in lowered_text for kw in lowered_keywords):
                continue
        else:  # OR
            if not any(kw in lowered_text for kw in lowered_keywords):
                continue

        # 收集命中片段
        hits = []
        for page in document.get("pages", []):
            page_text = page.get("text", "") or ""
            lowered_page_text = page_text.lower()
            for keyword, lowered_keyword in zip(keywords, lowered_keywords):
                if lowered_keyword in lowered_page_text:
                    context = get_context(page_text, keyword, size=50)
                    hits.append({
                        "page": page.get("page", 1),
                        "keyword": keyword,
                        "context": highlight_keywords(context, [keyword]),
                    })
                    break  # 每页只取第一个匹配的关键词，避免重复
            if len(hits) >= 5:  # 最多取5个页面
                break

        # 文件名命中但页面文本没有命中时，也返回一个可展示的结果
        if not hits:
            filename_hits = [kw for kw, lowered_kw in zip(keywords, lowered_keywords) if lowered_kw in filename.lower()]
            if filename_hits:
                hits.append({
                    "page": 1,
                    "keyword": " | ".join(filename_hits),
                    "context": highlight_keywords(f"文件名命中：{filename}", filename_hits),
                })

        if hits:
            # 计算得分：匹配到的关键词数量 / 总关键词数
            matched_kw = set()
            for hit in hits:
                for keyword in keywords:
                    if keyword.lower() in hit["keyword"].lower() or keyword.lower() in hit["context"].lower():
                        matched_kw.add(keyword)
            filename_bonus = 0.25 if any(kw in filename.lower() for kw in lowered_keywords) else 0
            score = min(1.0, (len(matched_kw) / len(keywords) if keywords else 0) + filename_bonus)
            results.append({
                "filename": document.get("filename"),
                "path": document.get("path"),
                "suffix": document.get("suffix"),
                "mtime": document.get("mtime"),
                "tags": document.get("tags", []),
                "hits": hits,
                "score": score,
            })

    # 按得分降序排列
    results.sort(key=lambda x: x["score"], reverse=True)
    return results


def fast_search_documents(documents, query, file_type="全部", limit=10):
    """
    极速搜索：仅匹配文件名和文本，不进行细粒度页面命中，返回快速结果
    """
    keywords = split_keywords(query)
    if not keywords:
        return []

    results = []
    for document in documents:
        if file_type != "全部" and document.get("suffix") != file_type:
            continue

        text = document.get("text", "")
        filename = document.get("filename", "")
        searchable_text = f"{filename}\n{text}"
        matched_keywords = [kw for kw in keywords if kw.lower() in searchable_text.lower()]
        if not matched_keywords:
            continue

        # 提取首个匹配页面
        hit_page = 1
        hit_text = text or filename
        for page in document.get("pages", []):
            page_text = page.get("text", "")
            if any(kw.lower() in page_text.lower() for kw in matched_keywords):
                hit_page = page.get("page", 1)
                hit_text = page_text
                break

        # 得分：匹配关键词数量 + 文件名匹配加分
        score = len(matched_keywords)
        if any(kw.lower() in filename.lower() for kw in keywords):
            score += 2

        results.append({
            "filename": filename,
            "path": document.get("path"),
            "suffix": document.get("suffix"),
            "mtime": document.get("mtime"),
            "tags": document.get("tags", [])[:3],
            "hits": [{
                "page": hit_page,
                "keyword": " | ".join(matched_keywords),
                "context": highlight_keywords(
                    get_context(hit_text, matched_keywords[0], size=36),
                    matched_keywords
                ),
            }],
            "score": score,
            "search_level": "fast",
        })

        if len(results) >= limit:
            break

    results.sort(key=lambda x: x.get("score", 0), reverse=True)
    return results


# -------- 辅助函数 --------
def match_time_filter(mtime, time_filter):
    if time_filter == "全部":
        return True
    days_map = {"最近一天": 1, "最近一周": 7, "最近一个月": 30}
    days = days_map.get(time_filter)
    if not days:
        return True
    return mtime >= time.time() - days * 86400


def get_context(text, keyword, size=50):
    """获取关键词周围的上下文"""
    position = text.find(keyword)
    if position == -1:
        return text[:size*2]
    start = max(position - size, 0)
    end = min(position + len(keyword) + size, len(text))
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(text) else ""
    return prefix + text[start:end] + suffix


def highlight_keywords(text, keywords):
    """用 <mark> 标签高亮关键词（用于 GUI 显示时可再替换）"""
    safe_text = html.escape(text)
    for kw in keywords:
        safe_kw = html.escape(kw)
        safe_text = safe_text.replace(safe_kw, f"<mark>{safe_kw}</mark>")
    return safe_text


def generate_tags(text, top_n=5):
    """利用 jieba 分词生成标签"""
    words = cut_words(text)
    valid_words = [w for w in words if len(w.strip()) > 1 and w not in STOP_WORDS]
    counter = Counter(valid_words)
    return [word for word, _ in counter.most_common(top_n)]


def cut_words(text):
    """分词，优先使用 jieba，否则用正则"""
    try:
        import jieba
        return list(jieba.cut(text))
    except Exception:
        # 简单中文/英文单词提取
        return re.findall(r"[\u4e00-\u9fa5]{2,}|[A-Za-z]{2,}", text)


def recommend_related(current_result, documents, top_n=3):
    """基于标签重合度推荐相关文档"""
    current_tags = set(current_result.get("tags", []))
    recs = []
    for doc in documents:
        if doc.get("path") == current_result.get("path"):
            continue
        overlap = len(current_tags.intersection(doc.get("tags", [])))
        if overlap > 0:
            recs.append((overlap, doc))
    recs.sort(key=lambda x: x[0], reverse=True)
    return [doc for _, doc in recs[:top_n]]