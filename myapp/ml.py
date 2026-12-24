"""Machine learning & NLP pipeline for ExamMind.

Provides:
1. PDF text extraction (via PyMuPDF).
2. Automatic topic segmentation (heading detection + TF-IDF boundary detection).
3. Extractive topic summarization (TF-IDF + TextRank via NumPy & NetworkX).
4. Automatic MCQ and Short-Answer question generation from topic text.
5. Student performance tracking, weak-topic detection, forgetting-curve
   priority scoring, and personalized revision recommendations.
"""

from __future__ import annotations

import math
import random
import re
from collections import Counter
from typing import Iterable

import numpy as np
import pymupdf
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from .models import ExamAnswer, Question, Topic, TopicPerformance

STOPWORDS = {
    'a', 'about', 'above', 'after', 'again', 'against', 'all', 'am', 'an', 'and',
    'any', 'are', 'as', 'at', 'be', 'because', 'been', 'before', 'being', 'below',
    'between', 'both', 'but', 'by', 'can', 'could', 'did', 'do', 'does', 'doing',
    'down', 'during', 'each', 'few', 'for', 'from', 'further', 'had', 'has', 'have',
    'having', 'he', 'her', 'here', 'hers', 'herself', 'him', 'himself', 'his', 'how',
    'i', 'if', 'in', 'into', 'is', 'it', 'its', 'itself', 'just', 'may', 'me', 'might',
    'more', 'most', 'must', 'my', 'myself', 'no', 'nor', 'not', 'now', 'of', 'off',
    'on', 'once', 'only', 'or', 'other', 'our', 'ours', 'ourselves', 'out', 'over',
    'own', 'same', 'she', 'should', 'so', 'some', 'such', 'than', 'that', 'the',
    'their', 'theirs', 'them', 'themselves', 'then', 'there', 'these', 'they',
    'this', 'those', 'through', 'to', 'too', 'under', 'until', 'up', 'very', 'was',
    'we', 'were', 'what', 'when', 'where', 'which', 'while', 'who', 'whom', 'why',
    'will', 'with', 'would', 'you', 'your', 'yours', 'yourself', 'yourselves',
    'also', 'using', 'used', 'use', 'often', 'known', 'called', 'many', 'one', 'two',
}

NON_CONCEPT_TERMS = {
    'pdf', 'page', 'pages', 'chapter', 'chapters', 'section', 'sections',
    'unit', 'units', 'module', 'modules', 'part', 'parts', 'topic', 'topics',
    'figure', 'fig', 'table', 'tables', 'diagram', 'chart', 'graph',
    'document', 'documents', 'doc', 'file', 'files', 'slide', 'slides',
    'note', 'notes', 'lecture', 'lectures', 'book', 'textbook', 'syllabus',
    'exam', 'exams', 'question', 'questions', 'answer', 'answers',
    'example', 'examples', 'summary', 'introduction', 'conclusion', 'overview',
    'title', 'author', 'copyright', 'http', 'https', 'www', 'com', 'org', 'edu',
    'following', 'above', 'below', 'based', 'etc',
}

HEADING_PATTERNS = [
    re.compile(r'^(?:chapter|unit|module|section|part|topic)\s+[\divxlcdm]+[:.\-\s]+(.+)$', re.IGNORECASE),
    re.compile(r'^(\d+(?:\.\d+){0,2})[.)]?\s+([A-Z][A-Za-z0-9 ,:\-()/&]{2,80})$'),
]


def _is_boilerplate_line(line: str) -> bool:
    """Return True if a line looks like PDF header/footer/page-number/filename noise."""
    stripped = line.strip()
    if not stripped:
        return True
    low = stripped.lower()
    if re.match(r'^page\s+\d+(?:\s+of\s+\d+)?$', low):
        return True
    if re.match(r'^\d+\s*/\s*\d+$', low):
        return True
    if re.search(r'\b\S+\.pdf\b', low):
        return True
    if low in {'pdf', 'table of contents', 'contents'}:
        return True
    if low.startswith(('http://', 'https://', 'www.', 'copyright ©', '© ')):
        return True
    return False


def extract_pdf_text(pdf_path: str) -> str:
    """Extract clean text from a PDF file using PyMuPDF."""
    document = pymupdf.open(pdf_path)
    try:
        pages = []
        for page in document:
            text = page.get_text('text')
            if text:
                clean_lines = [ln for ln in text.splitlines() if not _is_boilerplate_line(ln)]
                cleaned_page = '\n'.join(clean_lines).strip()
                if cleaned_page:
                    pages.append(cleaned_page)
        return '\n\n'.join(pages).strip()
    finally:
        document.close()


def _clean_whitespace(text: str) -> str:
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r'[a-zA-Z][a-zA-Z0-9\-]{1,}', text.lower())
    return [
        tok for tok in tokens
        if tok not in STOPWORDS and tok not in NON_CONCEPT_TERMS and len(tok) > 2
    ]


def _split_sentences(text: str) -> list[str]:
    cleaned = re.sub(r'\s+', ' ', text).strip()
    if not cleaned:
        return []
    raw = re.split(r'(?<=[.!?])\s+(?=[A-Z0-9])', cleaned)
    sentences = []
    for sent in raw:
        s = sent.strip()
        if len(s) >= 20 and len(s.split()) >= 4 and not _is_boilerplate_line(s):
            sentences.append(s)
    return sentences


def _build_tfidf_matrix(docs: list[str]) -> np.ndarray:
    """Build an L2-normalized TF-IDF matrix for a list of text documents."""
    tokenized = [_tokenize(d) for d in docs]
    vocab: dict[str, int] = {}
    df: Counter[str] = Counter()

    for tokens in tokenized:
        unique_tokens = set(tokens)
        for tok in unique_tokens:
            df[tok] += 1
        for tok in tokens:
            if tok not in vocab:
                vocab[tok] = len(vocab)

    if not vocab or not docs:
        return np.zeros((len(docs), 1), dtype=np.float64)

    n_docs = len(docs)
    n_terms = len(vocab)
    matrix = np.zeros((n_docs, n_terms), dtype=np.float64)

    for row_idx, tokens in enumerate(tokenized):
        if not tokens:
            continue
        tf = Counter(tokens)
        max_tf = max(tf.values())
        for tok, count in tf.items():
            col_idx = vocab[tok]
            idf = math.log((1 + n_docs) / (1 + df[tok])) + 1.0
            matrix[row_idx, col_idx] = (0.5 + 0.5 * (count / max_tf)) * idf

    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


def _is_heading_line(line: str) -> str | None:
    """Return a normalized heading title if the line looks like a section heading."""
    stripped = line.strip()
    if not stripped or len(stripped) > 90 or len(stripped) < 3:
        return None
    if stripped.endswith(('.', ',', ';', '?', '!')):
        return None

    for pattern in HEADING_PATTERNS:
        match = pattern.match(stripped)
        if match:
            return stripped[:200]

    words = stripped.split()
    if 1 <= len(words) <= 8:
        # All-caps heading (e.g., "DATABASE NORMALIZATION")
        if stripped.isupper() and any(c.isalpha() for c in stripped):
            return stripped.title()[:200]
        # Title-case short line without trailing punctuation
        alpha_words = [w for w in words if any(c.isalpha() for c in w)]
        if alpha_words and sum(1 for w in alpha_words if w[0].isupper()) >= max(1, len(alpha_words) - 1):
            if ':' not in stripped or stripped.endswith(':'):
                return stripped.rstrip(':')[:200]
    return None


def _infer_chunk_title(chunk_text: str, index: int) -> str:
    """Infer a concise topic title from the top TF-IDF / frequent keywords."""
    tokens = _tokenize(chunk_text)
    if not tokens:
        return f'Topic {index}'
    counts = Counter(tokens)
    top_words = [word.title() for word, _ in counts.most_common(3)]
    return ' & '.join(top_words[:2]) if len(top_words) >= 2 else top_words[0]


def segment_text_into_topics(
    text: str,
    fallback_title: str = 'General Study Notes',
    max_topics: int = 12,
) -> list[dict[str, str]]:
    """Segment extracted PDF text into coherent topics with titles and source_text."""
    cleaned = _clean_whitespace(text)
    if not cleaned:
        return []

    lines = [line.strip() for line in cleaned.split('\n')]
    sections: list[dict[str, str]] = []
    current_title: str | None = None
    current_lines: list[str] = []

    for line in lines:
        if not line:
            if current_lines and current_lines[-1] != '':
                current_lines.append('')
            continue
        heading = _is_heading_line(line)
        if heading:
            body = '\n'.join(current_lines).strip()
            if len(body) >= 60:
                sections.append({
                    'title': (current_title or fallback_title)[:200],
                    'source_text': body,
                })
            elif current_title and body:
                # Merge tiny orphan heading into next or keep if first
                pass
            current_title = heading
            current_lines = []
        else:
            current_lines.append(line)

    tail_body = '\n'.join(current_lines).strip()
    if len(tail_body) >= 40:
        sections.append({
            'title': (current_title or fallback_title)[:200],
            'source_text': tail_body,
        })

    # If heading detection yielded 0 or 1 large block, use TF-IDF paragraph boundary segmentation
    if len(sections) <= 1 and len(cleaned) > 600:
        paragraphs = [p.strip() for p in re.split(r'\n\s*\n', cleaned) if len(p.strip()) >= 40]
        if len(paragraphs) >= 3:
            tfidf = _build_tfidf_matrix(paragraphs)
            sims = [float(np.dot(tfidf[i], tfidf[i + 1])) for i in range(len(paragraphs) - 1)]
            threshold = float(np.percentile(sims, 30)) if sims else 0.1

            chunks: list[list[str]] = [[paragraphs[0]]]
            for idx, sim in enumerate(sims):
                current_len = sum(len(p) for p in chunks[-1])
                if (sim <= threshold and current_len >= 250) or current_len >= 1800:
                    chunks.append([paragraphs[idx + 1]])
                else:
                    chunks[-1].append(paragraphs[idx + 1])

            sections = []
            for idx, chunk in enumerate(chunks[:max_topics], start=1):
                chunk_text = '\n\n'.join(chunk)
                sections.append({
                    'title': _infer_chunk_title(chunk_text, idx)[:200],
                    'source_text': chunk_text,
                })

    if not sections:
        sections = [{'title': fallback_title[:200], 'source_text': cleaned}]

    # Deduplicate topic titles while preserving order
    seen_titles: Counter[str] = Counter()
    for sec in sections[:max_topics]:
        base = sec['title']
        seen_titles[base] += 1
        if seen_titles[base] > 1:
            sec['title'] = f"{base} ({seen_titles[base]})"[:200]

    return sections[:max_topics]


def _textrank_scores(sim_matrix: np.ndarray, damping: float = 0.85, max_iter: int = 100, tol: float = 1e-6) -> dict[int, float]:
    """Compute TextRank scores via power iteration using pure NumPy."""
    n = sim_matrix.shape[0]
    if n == 0:
        return {}
    row_sums = sim_matrix.sum(axis=1, keepdims=True)
    transition = np.where(row_sums > 0, sim_matrix / np.where(row_sums > 0, row_sums, 1.0), 1.0 / n)
    scores = np.full(n, 1.0 / n, dtype=np.float64)
    teleport = (1.0 - damping) / n
    for _ in range(max_iter):
        next_scores = teleport + damping * (transition.T @ scores)
        if np.abs(next_scores - scores).sum() < tol:
            scores = next_scores
            break
        scores = next_scores
    return {i: float(scores[i]) for i in range(n)}


def generate_topic_summary(text: str, max_sentences: int = 5) -> str:
    """Generate an extractive summary using TF-IDF cosine similarity and TextRank."""
    sentences = _split_sentences(text)
    if not sentences:
        return text.strip()[:500]
    if len(sentences) <= max_sentences:
        return ' '.join(sentences)

    tfidf = _build_tfidf_matrix(sentences)
    sim_matrix = np.dot(tfidf, tfidf.T)
    np.fill_diagonal(sim_matrix, 0.0)

    scores = _textrank_scores(sim_matrix)

    # Slight position boost for early sentences (often topic definitions)
    ranked = sorted(
        range(len(sentences)),
        key=lambda i: scores.get(i, 0.0) + (0.05 if i == 0 else 0.0),
        reverse=True,
    )
    selected_indices = sorted(ranked[:max_sentences])
    return ' '.join(sentences[i] for i in selected_indices)


def _is_valid_concept_term(term: str) -> bool:
    t = term.strip()
    if len(t) < 4:
        return False
    low = t.lower()
    if low in STOPWORDS or low in NON_CONCEPT_TERMS:
        return False
    words = [w.lower() for w in t.split()]
    if all(w in STOPWORDS or w in NON_CONCEPT_TERMS for w in words):
        return False
    if any(w in {'pdf', 'http', 'https', 'www'} for w in words):
        return False
    return True


def _extract_key_terms(text: str, max_terms: int = 60) -> list[str]:
    """Extract candidate key terms/phrases for question and distractor generation."""
    # Capitalized multi-word phrases and technical terms
    phrases = re.findall(r'\b[A-Z][a-zA-Z0-9\-]+(?:\s+[A-Z][a-zA-Z0-9\-]+){0,2}\b', text)
    phrase_counts = Counter(
        p.strip() for p in phrases
        if _is_valid_concept_term(p)
    )

    tokens = _tokenize(text)
    token_counts = Counter(tokens)

    candidates: list[str] = []
    seen_lower: set[str] = set()

    for phrase, _ in phrase_counts.most_common(max_terms):
        low = phrase.lower()
        if low not in seen_lower and _is_valid_concept_term(phrase):
            seen_lower.add(low)
            candidates.append(phrase)

    for tok, _ in token_counts.most_common(max_terms * 2):
        if tok not in seen_lower and _is_valid_concept_term(tok):
            seen_lower.add(tok)
            candidates.append(tok.title())
        if len(candidates) >= max_terms:
            break

    return candidates


def _mask_term_in_sentence(sentence: str, term: str) -> str | None:
    pattern = re.compile(rf'\b{re.escape(term)}\b', re.IGNORECASE)
    if not pattern.search(sentence):
        return None
    return pattern.sub('______', sentence, count=1)


def generate_questions_for_topic(
    topic: Topic,
    num_mcq: int | None = None,
    num_short: int | None = None,
    replace_existing: bool = False,
    seed: int | None = None,
) -> list[Question]:
    """Generate MCQ and short-answer questions from a Topic's source_text/summary.

    When num_mcq or num_short is None, generates the maximum possible unique
    questions from all informative sentences in the topic.
    """
    source = (topic.source_text or topic.summary or '').strip()
    if not source:
        return []

    rng = random.Random(seed if seed is not None else topic.id)
    sentences = _split_sentences(source)
    if not sentences:
        return []

    # Collect pool of key terms from this topic and sibling topics in the same material
    key_terms = _extract_key_terms(source, max_terms=80)
    sibling_texts = list(
        Topic.objects.filter(material=topic.material)
        .exclude(id=topic.id)
        .values_list('source_text', flat=True)[:10]
    )
    global_pool = list(key_terms)
    for st in sibling_texts:
        if st:
            for t in _extract_key_terms(st, max_terms=25):
                if t.lower() not in {x.lower() for x in global_pool}:
                    global_pool.append(t)

    # Fallback generic distractors if material is very short
    fallback_distractors = [
        'Abstraction', 'Encapsulation', 'Normalization', 'Optimization',
        'Compilation', 'Recursion', 'Validation', 'Serialization',
    ]
    for fb in fallback_distractors:
        if fb.lower() not in {x.lower() for x in global_pool}:
            global_pool.append(fb)

    created_questions: list[Question] = []

    with transaction.atomic():
        if replace_existing:
            Question.objects.filter(topic=topic).delete()
            existing_texts: set[str] = set()
        else:
            existing_texts = set(
                Question.objects.filter(topic=topic).values_list('question_text', flat=True)
            )

        used_sentences: set[int] = set()
        # 1. Generate MCQs
        mcq_count = 0
        for sent_idx, sentence in enumerate(sentences):
            if num_mcq is not None and mcq_count >= num_mcq:
                break

            # Find a key term present in this sentence
            matched_term = None
            for term in key_terms:
                if _is_valid_concept_term(term) and re.search(rf'\b{re.escape(term)}\b', sentence, re.IGNORECASE):
                    matched_term = term
                    break

            if not matched_term:
                sent_tokens = [t for t in _tokenize(sentence) if _is_valid_concept_term(t)]
                if sent_tokens:
                    matched_term = max(sent_tokens, key=len).title()

            if not matched_term or not _is_valid_concept_term(matched_term):
                continue

            blanked = _mask_term_in_sentence(sentence, matched_term)
            if not blanked:
                continue

            q_text = f'Fill in the blank based on {topic.title}: "{blanked}"'
            if q_text in existing_texts:
                continue

            distractors = [
                t for t in global_pool
                if t.lower() != matched_term.lower()
                and matched_term.lower() not in t.lower()
                and t.lower() not in matched_term.lower()
                and _is_valid_concept_term(t)
            ]
            if len(distractors) < 3:
                continue

            chosen_distractors = rng.sample(distractors[:20], 3)
            options = [matched_term] + chosen_distractors
            rng.shuffle(options)
            correct_letter = ['A', 'B', 'C', 'D'][options.index(matched_term)]

            q = Question.objects.create(
                topic=topic,
                question_type='mcq',
                question_text=q_text,
                option_a=options[0][:500],
                option_b=options[1][:500],
                option_c=options[2][:500],
                option_d=options[3][:500],
                correct_answer=correct_letter,
                explanation=sentence[:1000],
            )
            created_questions.append(q)
            existing_texts.add(q_text)
            used_sentences.add(sent_idx)
            mcq_count += 1

        # 2. Generate Short-Answer Questions
        short_candidates = [
            (idx, s) for idx, s in enumerate(sentences)
            if idx not in used_sentences
        ] or list(enumerate(sentences))

        short_count = 0
        for _, sentence in short_candidates:
            if num_short is not None and short_count >= num_short:
                break

            matched_term = None
            for term in key_terms:
                if _is_valid_concept_term(term) and re.search(rf'\b{re.escape(term)}\b', sentence, re.IGNORECASE):
                    matched_term = term
                    break

            if matched_term:
                q_text = f'Briefly explain "{matched_term}" in the context of {topic.title}.'
            else:
                q_text = f'Summarize the key concept described in {topic.title} regarding: "{sentence[:90]}..."'

            if q_text in existing_texts:
                continue

            q = Question.objects.create(
                topic=topic,
                question_type='short',
                question_text=q_text,
                correct_answer=sentence[:500],
                explanation=f'From {topic.title}: {sentence[:500]}',
            )
            created_questions.append(q)
            existing_texts.add(q_text)
            short_count += 1

    return created_questions


def process_study_material(
    material,
    auto_generate_topics: bool = True,
    auto_generate_questions: bool = True,
    num_mcq: int | None = None,
    num_short: int | None = None,
    replace_existing: bool = False,
) -> dict:
    """Full ML pipeline for a StudyMaterial: extract PDF -> segment topics -> summarize -> generate questions."""
    material.status = 'processing'
    material.save(update_fields=['status'])

    try:
        extracted_text = extract_pdf_text(material.pdf_file.path)
        if not extracted_text.strip():
            material.status = 'failed'
            material.save(update_fields=['status'])
            raise ValueError('No readable text found in this PDF. It may be a scanned document.')

        material.extracted_text = extracted_text
        material.status = 'ready'
        material.processed_at = timezone.now()
        material.save()

        created_topics: list[Topic] = []
        questions_created = 0

        if auto_generate_topics:
            if replace_existing:
                Topic.objects.filter(material=material).delete()

            existing_titles = set(
                Topic.objects.filter(material=material).values_list('title', flat=True)
            )
            segments = segment_text_into_topics(
                extracted_text,
                fallback_title=material.title,
            )

            for seg in segments:
                if seg['title'] in existing_titles and not replace_existing:
                    topic = Topic.objects.filter(material=material, title=seg['title']).first()
                else:
                    summary = generate_topic_summary(seg['source_text'])
                    topic = Topic.objects.create(
                        material=material,
                        title=seg['title'],
                        summary=summary,
                        source_text=seg['source_text'],
                    )
                    created_topics.append(topic)

                if topic and auto_generate_questions:
                    if replace_existing or not topic.questions.exists():
                        qs = generate_questions_for_topic(
                            topic,
                            num_mcq=num_mcq,
                            num_short=num_short,
                            replace_existing=replace_existing,
                        )
                        questions_created += len(qs)

        return {
            'material': material,
            'topics': created_topics,
            'total_topics': Topic.objects.filter(material=material).count(),
            'questions_created': questions_created,
        }
    except Exception:
        material.status = 'failed'
        material.save(update_fields=['status'])
        raise


def update_topic_performance(user_profile, attempt) -> None:
    """Recalculate and save per-topic totals for a completed exam attempt."""
    answers = (
        ExamAnswer.objects.filter(attempt=attempt)
        .values('question__topic_id')
        .annotate(total=Count('id'), correct=Count('id', filter=Q(is_correct=True)))
    )

    for row in answers:
        total = row['total']
        correct = row['correct']
        performance, _ = TopicPerformance.objects.get_or_create(
            user=user_profile,
            topic_id=row['question__topic_id'],
        )
        performance.attempts_count += 1
        performance.correct_answers += correct
        performance.total_answers += total
        performance.average_percentage = round(
            performance.correct_answers * 100 / performance.total_answers, 2
        ) if performance.total_answers else 0
        performance.last_studied_at = attempt.completed_at or timezone.now()
        performance.save()


def _compute_priority_score(performance: TopicPerformance, weak_threshold: float) -> float:
    """Compute a revision priority score (0-100, higher = more urgent to revise)."""
    accuracy_gap = max(0.0, 100.0 - float(performance.average_percentage))
    days_since = 0.0
    if performance.last_studied_at:
        days_since = max(0.0, (timezone.now() - performance.last_studied_at).total_seconds() / 86400.0)
    recency_penalty = min(20.0, days_since * 1.5)
    low_practice_boost = 10.0 if performance.attempts_count < 2 else 0.0
    weak_bonus = 15.0 if performance.average_percentage < weak_threshold else 0.0
    return round(min(100.0, accuracy_gap * 0.7 + recency_penalty + low_practice_boost + weak_bonus), 2)


def get_revision_recommendations(
    user_profile,
    weak_threshold: float = 60,
    moderate_threshold: float = 75,
) -> list[dict]:
    """Return topic performance with priority score and personalized revision advice."""
    rows = TopicPerformance.objects.filter(user=user_profile).select_related('topic', 'topic__material')
    recommendations = []
    for row in rows:
        acc = float(row.average_percentage)
        weak = acc < weak_threshold
        if weak:
            level = 'weak'
            action = 'Review summary and retake topic practice MCQs'
            tip = (
                f'Your accuracy in {row.topic.title} is {acc:.1f}%. '
                f'Review its summary and practice key questions before your next exam.'
            )
        elif acc < moderate_threshold:
            level = 'moderate'
            action = 'Practice targeted questions to reach mastery'
            tip = (
                f'You are at {acc:.1f}% in {row.topic.title}. '
                f'A short practice session will push this into your strong topics.'
            )
        else:
            level = 'strong'
            action = 'Periodic spaced review'
            tip = f'Keep {row.topic.title} fresh ({acc:.1f}%) with a quick review later.'

        recommendations.append({
            'topic_id': row.topic_id,
            'topic': row.topic.title,
            'material_id': row.topic.material_id,
            'material_title': row.topic.material.title,
            'accuracy': acc,
            'attempts': row.attempts_count,
            'correct_answers': row.correct_answers,
            'total_answers': row.total_answers,
            'last_studied_at': row.last_studied_at.isoformat() if row.last_studied_at else None,
            'is_weak': weak,
            'level': level,
            'priority_score': _compute_priority_score(row, weak_threshold),
            'recommended_action': action,
            'tip': tip,
        })
    return sorted(recommendations, key=lambda item: (-item['priority_score'], item['accuracy']))


def generate_attempt_feedback_and_tips(
    user_profile,
    attempt,
    topic_ids: Iterable[int] | None = None,
    weak_threshold: float = 60,
) -> tuple[str, str]:
    """Generate personalized feedback and revision tips for a completed ExamAttempt."""
    pct = float(attempt.percentage)
    if pct >= 80:
        feedback = 'Excellent performance! Keep practising to maintain mastery.'
    elif pct >= 50:
        feedback = 'Good effort. Revise the topics where you made mistakes.'
    else:
        feedback = 'You need more practice. Review your study materials and topic summaries.'

    qs = TopicPerformance.objects.filter(
        user=user_profile,
        average_percentage__lt=weak_threshold,
    ).select_related('topic').order_by('average_percentage')

    if topic_ids is not None:
        qs = qs.filter(topic_id__in=list(topic_ids))

    if qs.exists():
        weak_list = ', '.join(
            f'{tp.topic.title} ({tp.average_percentage:.0f}%)' for tp in qs
        )
        revision_tips = f'Priority topics to revise: {weak_list}.'
    else:
        revision_tips = 'No major weak topics identified. Continue periodic revision.'

    return feedback, revision_tips


def predict_exam_readiness(user_profile, topic_ids: Iterable[int] | None = None) -> dict:
    """Estimate student exam readiness (0-100) from historical TopicPerformance."""
    qs = TopicPerformance.objects.filter(user=user_profile).select_related('topic')
    if topic_ids is not None:
        qs = qs.filter(topic_id__in=list(topic_ids))

    performances = list(qs)
    if not performances:
        return {
            'readiness_score': 0.0,
            'readiness_level': 'No Data',
            'topics_evaluated': 0,
            'weak_topic_count': 0,
            'focus_topics': [],
        }

    # Weight accuracy by log(1 + total_answers) so well-tested topics carry more confidence
    weighted_sum = 0.0
    weight_total = 0.0
    weak_topics = []
    for perf in performances:
        weight = math.log1p(max(1, perf.total_answers))
        weighted_sum += float(perf.average_percentage) * weight
        weight_total += weight
        if perf.average_percentage < 60:
            weak_topics.append({
                'topic_id': perf.topic_id,
                'topic': perf.topic.title,
                'accuracy': float(perf.average_percentage),
            })

    readiness = round(weighted_sum / weight_total, 2) if weight_total else 0.0
    if readiness >= 80:
        level = 'Exam Ready'
    elif readiness >= 60:
        level = 'Good'
    elif readiness >= 40:
        level = 'Needs Revision'
    else:
        level = 'Not Ready'

    weak_topics.sort(key=lambda item: item['accuracy'])
    return {
        'readiness_score': readiness,
        'readiness_level': level,
        'topics_evaluated': len(performances),
        'weak_topic_count': len(weak_topics),
        'focus_topics': weak_topics[:5],
    }
