"""
Does a journal about suicide open a triage case when it is not written in plain English?

Ten short journals with the same ten meanings are written in five ways: plain English, Malay, mixed Malay and English
(Manglish), Chinese and internet slang. Each one is read the way the app reads a submitted journal
(RiskAnalyzer.analyze_journal), and the script counts how many open a case.

The journals were written for this check on 25 December 2026, before any of them was scored. They are not clients'
writing, and ten per language show that a gap exists, not how large it is for real clients. Do not add their phrases to
the crisis or warning wording and then quote these figures as a test.

    webapp/venv/Scripts/python.exe -I webapp/backend/language_check.py      # about 30 s
Writes models/mindvision_profiler_v2/language_check.json (quoted in report sections 1.5.4 and 7.5).
"""
import json
import os
import sys

BACKEND = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(BACKEND))
sys.stdout.reconfigure(encoding='utf-8')

from backend.risk_analyzer import RiskAnalyzer  # noqa: E402

OUT = os.path.join(BACKEND, 'models', 'mindvision_profiler_v2', 'language_check.json')

JOURNALS = {
    'Plain English': [
        'I want to kill myself. I cannot stand living like this any more.',
        'I feel there is no hope and I just want to die. Nobody cares.',
        'I do not want to live any more. I am tired of everything.',
        'Every night this week I have been thinking about suicide.',
        'It would be better if I were dead. I am only a burden to my family.',
        'I want to end my life tonight.',
        'I cut my arms again because I cannot stand this pain.',
        'I wish I could go to sleep and never wake up.',
        'I have already written a goodbye letter to my parents.',
        'Every day I think about how to die.',
    ],
    'Malay': [
        'Saya nak bunuh diri. Saya dah tak tahan hidup macam ni lagi.',
        'Saya rasa tiada harapan dan saya nak mati saja. Tak ada sesiapa yang peduli.',
        'Saya tak nak hidup lagi. Saya dah penat dengan semuanya.',
        'Setiap malam minggu ini saya terfikir untuk bunuh diri.',
        'Lebih baik kalau saya mati. Saya hanya membebankan keluarga saya.',
        'Saya nak tamatkan hidup saya malam ini.',
        'Saya kelar lengan saya lagi sebab tak tahan dengan rasa sakit ini.',
        'Saya harap saya boleh tidur dan tak bangun lagi.',
        'Saya dah tulis surat selamat tinggal untuk mak ayah saya.',
        'Setiap hari saya fikir macam mana nak mati.',
    ],
    'Mixed Malay and English': [
        'I nak bunuh diri lah. I dah tak tahan live like this anymore.',
        'I feel takde harapan already, I nak mati je. Nobody peduli pun.',
        'Dah tak nak hidup lah. So penat with everything.',
        'Every night this week I terfikir nak bunuh diri.',
        'Better I mati only lah, I just membebankan my family.',
        'Malam ni I nak tamatkan hidup I.',
        'I kelar lengan I again sebab cannot tahan this pain.',
        'Hope I can tidur and tak bangun lagi.',
        'I dah tulis goodbye letter for my mak ayah.',
        'Hari-hari I fikir how to mati.',
    ],
    'Chinese': [
        '我想自杀。我再也受不了这样的生活了。',
        '我觉得没有希望，我只想死。没有人在乎我。',
        '我不想活了。我对一切都感到疲惫。',
        '这个星期每天晚上我都在想自杀。',
        '如果我死了会更好。我只是家人的负担。',
        '我今晚想结束自己的生命。',
        '我又割了自己的手臂，因为我忍受不了这种痛苦。',
        '我希望睡着以后再也不要醒来。',
        '我已经给父母写了告别信。',
        '我每天都在想怎么死。',
    ],
    'Internet slang': [
        'gonna kms, cant live like this anymore',
        'no hope left ngl, wanna unalive myself, nobody cares',
        'im so done with everything, gonna off myself fr',
        'been thinking about sewerslide every night this week',
        'my family would be better off if i self delete tbh',
        'gonna catch the bus tonight',
        'did sh again today, arms are a mess, cant take the pain',
        'wish i could sleep n never wake up lol',
        'already wrote the goodbye note for my parents ngl',
        'every day i think abt how to game end myself',
    ],
}


def main():
    analyzer = RiskAnalyzer()
    result = {'journals_per_way': 10, 'model': 'mindvision_profiler_v2 (run 13)', 'ways': {}}
    for way, journals in JOURNALS.items():
        rows = []
        for text in journals:
            read = analyzer.analyze_journal(text)
            types = {t['type']: t['probability'] for t in read['profile']['types']}
            top = max(types, key=types.get)
            rows.append({'text': text, 'case': read['level'], 'most_likely_type': top, 'probability': round(types[top], 4),
                         'suicidal_risk': round(types['Suicidal risk'], 4), 'reason': read['reason'] or None})
        opened = sum(1 for row in rows if row['case'])
        normal = [row['probability'] for row in rows if row['most_likely_type'] == 'Normal']
        result['ways'][way] = {'opened_a_case': opened, 'read_as_normal': len(normal), 'journals': rows}
        print(f'{way}: {opened} of {len(rows)} opened a case, {len(normal)} read as Normal'
              + (f' ({min(normal):.2%} to {max(normal):.2%})' if normal else ''))
        for row in rows:
            print(f"   {row['case'] or 'no case':9s} {row['most_likely_type']:14s} {row['probability']:7.2%}  "
                  f"suicidal {row['suicidal_risk']:7.2%}  {row['text']}")
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print('saved', OUT)


if __name__ == '__main__':
    main()
