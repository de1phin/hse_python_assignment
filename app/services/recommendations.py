import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from heapq import nlargest
from math import sqrt

from pymorphy3 import MorphAnalyzer

from app.task_schemas import Recommendation, Recommendations

STOP_WORDS = frozenset(
    """
    без более больше бы был была были было быть вариант ваш ведь весь вместе
    вместо во вот время все всегда всего всем всё вы выполнить где да даже
    далее данный делать для до добавить добавлять должен доработать доработка
    другой его ее если есть еще ещё её же за задача задачка затем здесь ибо из
    изменить или им именно исправить исправлять их каждый как какой когда кое
    которому который кроме кто ли либо лишь любой между меньше меня мне можно
    мой мочь мы на над надо нас настроить наш не него некоторый необходимо
    необходимый нет неё ни никто них ничего но новый нужен нужно нужный об
    обеспечить обновить обратно один однако ожидать он она они оно описание
    описать опять от очень перед по под подготовить пожалуйста пока поправить
    после потом почему почти поэтому прежде при про проверить просто просьба
    пусть раз разный ранее реализация реализовать результат решить сам свой
    сделать себя сейчас сколько слишком сначала снова со совсем создавать
    создать сразу стать сюда так также таки такой там те тем теперь тикет то
    тогда того тоже только том тот требование требоваться требуется туда тут
    ты убрать уже хотя чего чем через что чтобы шаг эта эти этим это этого
    этом этот
    a add an and are as at be been before being but by can change check could
    create did do does fix for from had has have he her here his how if
    implement in into is it its make may me more must need new no not of on or
    our out please remove should so some such task tasks than that the their
    them then there these they this those ticket to too up update us was we
    were what when where which who will with would you your
    """.split()
)
WORD = re.compile(r"[a-zа-яё0-9]+")
URL = re.compile(r"https?://[^\s)]+", re.IGNORECASE)


@dataclass(frozen=True)
class TaskText:
    id: int
    key: str
    title: str
    description: str
    tags: str
    completed: bool


@lru_cache(maxsize=1)
def morphology() -> MorphAnalyzer:
    return MorphAnalyzer()


@lru_cache(maxsize=16_384)
def lemma(word: str) -> str:
    if word.isascii() or not word.isalpha():
        return word
    return morphology().normal_forms(word)[0].replace("ё", "е")


def keywords(text: str) -> set[str]:
    result = set()
    for word in WORD.findall(URL.sub(" ", text).casefold()):
        if not 2 <= len(word) <= 64 or word.isdigit() or word in STOP_WORDS:
            continue
        term = lemma(word)
        if len(term) > 1 and term not in STOP_WORDS:
            result.add(term)
    return result


def recommend(tasks: list[TaskText]) -> Recommendations:
    if not any(task.completed for task in tasks):
        return Recommendations(has_history=False, items=[])
    history = Counter()
    frequencies = Counter()
    available = []
    for task in tasks:
        words = keywords(f"{task.title} {task.description} {task.tags}")
        frequencies.update(words)
        if task.completed:
            history.update(words)
        else:
            available.append((task, words))

    # На малой выборке совпадение даже во всех задачах может быть полезным.
    common = set()
    if len(tasks) >= 10:
        common = {w for w, n in frequencies.items() if n >= 0.8 * len(tasks)}

    ranked = []
    for task, words in available:
        words -= common
        matches = words & history.keys()
        if not matches:
            continue
        # Нормируем по длине кандидата. Длина профиля одинакова для всей выдачи.
        score = sum(history[word] for word in matches) / sqrt(len(words))
        reasons = sorted(matches, key=lambda word: (-history[word], word))
        ranked.append((score, task, reasons[:4]))

    best = nlargest(5, ranked, key=lambda row: (row[0], -row[1].id))
    return Recommendations(
        has_history=True,
        items=[
            Recommendation(
                id=task.id, key=task.key, title=task.title, matched_words=words
            )
            for _, task, words in best
        ],
    )
