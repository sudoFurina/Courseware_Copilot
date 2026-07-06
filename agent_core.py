import re

from search_engine import search_documents


QUESTION_STOP_WORDS = {
    "老师", "哪些", "课件", "文件", "资料", "里面", "在哪", "哪里", "讲过", "提到",
    "帮我", "一下", "总结", "重点", "根据", "生成", "复习题", "我想", "复习", "相关",
    "什么", "怎么", "如何", "为什么", "the", "is", "are", "what", "how", "where",
}


def strip_html(text):
    text = re.sub(r"</?mark>", "", text or "")
    return re.sub(r"<[^>]+>", "", text)


def extract_query_terms(question: str) -> str:
    question = (question or "").strip()
    if not question:
        return ""

    cleaned = re.sub(r"[，。！？、；：,.!?;:\[\]（）()《》\"']", " ", question)
    try:
        import jieba

        words = list(jieba.cut(cleaned))
    except Exception:
        words = re.findall(r"[\u4e00-\u9fa5]{2,}|[A-Za-z0-9_]{2,}", cleaned)

    terms = []
    for word in words:
        word = word.strip()
        if len(word) < 2 or word in QUESTION_STOP_WORDS:
            continue
        for stop in QUESTION_STOP_WORDS:
            if stop in word and word != stop:
                word = word.replace(stop, "")
        word = word.strip()
        if len(word) >= 2 and word not in terms:
            terms.append(word)

    return " ".join(terms) if terms else question


def generate_agent_answer(question, results):
    if not results:
        return (
            f"我没有在本地课件中找到与「{question}」相关的内容。\n\n"
            "你可以换一个关键词，或者先确认左侧已经选择正确的资料文件夹并完成读取。"
        )

    top_result = results[0]
    top_hit = (top_result.get("hits") or [{}])[0]
    top_context = strip_html(top_hit.get("context", ""))

    lines = [
        f"根据你的问题「{question}」，我在本地课件库中找到了 {len(results)} 个相关文件。",
        "",
        "核心回答：",
        "我会基于检索到的课件片段进行整理，不编造课件之外的内容。",
    ]

    if top_context:
        lines.append(
            f"最相关的片段来自《{top_result.get('filename')}》第 {top_hit.get('page', 1)} 页，内容提到：{top_context}"
        )

    tags = []
    for result in results[:3]:
        for tag in result.get("tags", []):
            if tag not in tags:
                tags.append(tag)

    if tags:
        lines.extend(["", "建议继续复习："])
        lines.extend([f"- {tag}" for tag in tags[:5]])

    lines.extend(["", "参考来源："])
    for index, result in enumerate(results[:5], start=1):
        hit = (result.get("hits") or [{}])[0]
        lines.append(f"{index}. {result.get('filename')}，第 {hit.get('page', 1)} 页")

    return "\n".join(lines)


def run_courseware_agent(question, documents, file_type="全部", time_filter="全部"):
    keywords = extract_query_terms(question)
    results = search_documents(documents, keywords, file_type=file_type, time_filter=time_filter, mode="OR")
    return {
        "question": question,
        "keywords": keywords,
        "answer": generate_agent_answer(question, results),
        "results": results,
    }


def generate_review_questions(topic, results):
    topic = (topic or "这个知识点").strip()
    if not results:
        return [
            f"1. 请先在本地课件中找到与「{topic}」相关的资料，再整理它的定义。",
            f"2. 「{topic}」通常会和哪些概念一起出现？请结合课件补充。",
            f"3. 请用自己的话说明「{topic}」在课程中的应用场景。",
        ]

    first = results[0]
    hit = (first.get("hits") or [{}])[0]
    source = f"《{first.get('filename')}》第 {hit.get('page', 1)} 页"
    return [
        f"1. 根据{source}，请概括「{topic}」的核心含义。",
        f"2. 「{topic}」在课件中和哪些关键词或 tags 有关联？请举例说明。",
        f"3. 如果考试中出现「{topic}」相关简答题，你会从哪三个角度作答？",
    ]