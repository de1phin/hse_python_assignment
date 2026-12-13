from datetime import date, timedelta

from app.task_schemas import ProfileStats

MONTHS = "Янв Фев Мар Апр Май Июн Июл Авг Сен Окт Ноя Дек".split()
DAY = timedelta(days=1)


def activity_calendar(stats: ProfileStats, today: date, year: int | None) -> dict:
    first = min(stats.created, default=today).year
    years = range(today.year, first - 1, -1)
    if year in years:
        start = date(year, 1, 1)
        end = min(today, date(year, 12, 31))
    else:
        year = None
        end = today
        tomorrow = today + DAY
        # 29 февраля предыдущего года может не существовать.
        start = date(tomorrow.year - 1, tomorrow.month, 1) + DAY * (tomorrow.day - 1)

    monday = start - DAY * start.weekday()
    weeks = []
    previous = None
    total = 0
    while monday <= end:
        days = []
        for i in range(7):
            day = monday + DAY * i
            if start <= day <= end:
                done = stats.completed.get(day, 0)
                total += done
                days.append((day, done, stats.created.get(day, 0)))
            else:
                days.append(None)
        month = max(monday, start).month
        label = ""
        if month != previous and (monday + DAY * 14).month == month:
            label = MONTHS[month - 1]
        weeks.append((label, days))
        previous = month
        monday += DAY * 7
    return {
        "stats": stats,
        "years": years,
        "year": year,
        "weeks": weeks,
        "end": end,
        "total": total,
    }
