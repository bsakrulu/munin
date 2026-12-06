# PR kontrolü kuralları

## Hazır demeden önce
PR açmadan, her push'tan önce ve "merge edeyim mi" sorusunda pr-kontrol skill'indeki altı madde
yapılır; biri eksikse "hazır" denmez.

## Yorumlar
Satır yorumları `gh api .../pulls/<no>/comments` ile okunur; `gh pr view` bunları göstermez.
GitHub'a cevap kullanıcının onayıyla gider.

## Yetki
Her yeni uç için girişsiz 401 ve sıradan kullanıcı 403 testi yazılır.
