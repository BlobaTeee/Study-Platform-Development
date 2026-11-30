from __future__ import annotations


def build_reminder(notebook_title: str, scheduled_for, question_count: int,
                   duration_minutes: int, url: str, lang: str = 'en') -> tuple[str, str]:
    notebook_title = ' '.join(notebook_title.split())

    zone = scheduled_for.strftime('%Z')

    if lang == 'vi':
        when = (f'{scheduled_for.day} tháng {scheduled_for.month} {scheduled_for.year} '
                f'lúc {scheduled_for:%H:%M}')
        if zone:
            when = f'{when} {zone}'
        subject = f'Bài tự kiểm tra {notebook_title} sắp tới'
        body = (
            f'Bạn đã lên lịch một bài tự kiểm tra cho {notebook_title}.\n\n'
            f'Khi nào: {when}\n'
            f'Đề: {question_count} câu, {duration_minutes} phút\n\n'
            f'Làm bài tại: {url}\n\n'
            f'— StudyFlow\n'
        )
        return subject, body

    when = scheduled_for.strftime('%d %B %Y at %H:%M').lstrip('0')
    if zone:
        when = f'{when} {zone}'

    subject = f'Your {notebook_title} mock test is coming up'
    body = (
        f'You planned a mock test on {notebook_title}.\n\n'
        f'When: {when}\n'
        f'Paper: {question_count} questions, {duration_minutes} minutes\n\n'
        f'Sit it here: {url}\n\n'
        f'— StudyFlow\n'
    )
    return subject, body
