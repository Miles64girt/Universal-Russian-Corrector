import gzip, re
from wordfreq import top_n_list, zipf_frequency
words = top_n_list('ru', 120000)
seen = set()
rows = []
cyr = re.compile(r'^[а-яё-]{2,}$')
for w in words:
    w = w.strip().lower()
    if not cyr.match(w) or w in seen:
        continue
    seen.add(w)
    z = zipf_frequency(w, 'ru')
    if z < 1.5:
        continue
    rows.append(f"{w}\t{z:.2f}")
rows.sort(key=lambda r: -float(r.split('\t')[1]))
with gzip.open('resources/ru_frequency.tsv.gz', 'wt', encoding='utf-8', newline='\n') as f:
    f.write('# Russian word frequencies derived from wordfreq 3.1.1 (Apache-2.0 metadata);\n')
    f.write('# underlying corpora include Wikipedia, OpenSubtitles, OPUS (CC BY-SA 4.0).\n')
    f.write('# Used only to rank spelling suggestions locally. Format: word<TAB>zipf\n')
    f.write('\n'.join(rows))
print(len(rows), 'words')
import os
print(os.path.getsize('resources/ru_frequency.tsv.gz')/1024/1024, 'MB')
print(rows[:10])
