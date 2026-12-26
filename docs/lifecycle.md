# 種族ごとの成長と、家族からの学び

CLI で新たに作る標準世界と交差点では、基準寿命80年で成長段階と行動資格を決め、
出身地域に婚姻の慣習を設定します。設定は通常の v9 セーブに含まれます。
設定を持たない既存セーブ、未指定のバンドル、素の `World()` は従来の条件で動きます。
監査スクリプトの旧設定も比較用に残してあります。

## 日本語で試す

リポジトリ直下で実行します。新しいファイル名を指定してください。既存ファイルは上書きしません。

```bash
python -m scripts.lifecycle_audit --seeds 7 --years 30 --locale ja --save life.json
python -m fantasy_simulator
```

メインメニューの「保存済みシミュレーションを読み込む」から `life.json` を開きます。
家系図とキャラクターストーリーで誕生・親の手ほどき・成人を追えます。最初から進めたい場合は
`--years 0` にします。これは20人の住人がいる、基準寿命80年の Aethoria です。
世界設定のファイルと進行済みのセーブファイルは別物です。

## 設定

既存の設定バンドルを複製し、`world_definition` に次の項目を足します。
基準寿命だけでも全種族に発達段階と行動制限が有効になります。下の条件表は上書き例です。

```json
{
  "lifecycle_reference_lifespan_years": 80,
  "lifecycle_minimum_stages": {
    "meeting": "apprentice",
    "skill_training": "apprentice",
    "adventure_leader": "prime",
    "transport": "prime",
    "rescue": "prime"
  }
}
```

個別の `races` 項目も任意で上書きできます。既存の種族名や能力補正は維持してください。

```json
{
  "name": "Elf",
  "lifespan_years": 600,
  "maturity_ratio": 0.20,
  "prime_ratio": 0.40,
  "middle_ratio": 0.70,
  "old_ratio": 0.90
}
```

全項目を含むバンドルの検査は `python -m fantasy_simulator.content validate bundle.json` です。
プログラムからは `World.apply_setting_bundle(bundle)` で適用し、初期人物も
`CharacterCreator(setting_bundle=bundle)` で作ります。参照例は
[`scripts/lifecycle_audit.py`](../scripts/lifecycle_audit.py) です。

- **成年の境界**は `maturity_ratio`、なければ `18 / 基準寿命`。基準寿命もなければ暦年18歳です。
  寿命に対する現在年齢の比率で比較するため、13.5歳相当は満14歳からです。見習いは成年の半分から。
- 身体の変化は `young → prime → middle → old`。後ろ3段階の既定の開始比率は
  `0.35 < 0.60 < 0.85` です。各比率は0より大きく1未満。成年より先に身体の段階が
  進んでも、独立行動の資格は早まりません。最低段階の指定はその段階以降を許します。
- 指定できる種別は `meeting`、`skill_training`、`journey`、`discovery`、`battle`、
  `relationship_turning_point`、`marriage`（交際含む）、`birth`（両親）、
  `adventure`（全員）、`adventure_leader`（単独も含む）、`rescue`、`transport`。
  未指定は `young`（成年以上）。`apprentice` を許せるのは出会いと訓練だけです。
  遠征時は全員の条件に隊長・救助・輸送の条件を重ねます。救助される人には適用しません。
- 種族の比率または条件表だけでも、全種族で年齢制限が働きます。種族の混ざった家族で、
  設定していない種族を継いだ子だけが出生直後に出発するのを防ぐためです。
  **時間の換算**が働くのは基準寿命を明示した場合だけです。
- 基準寿命は18より大きい整数です。初期年齢は16～55歳、テンプレートは20～40歳、
  対話作成は15～80歳を各寿命に比例して換算します。師弟の年齢差と上下も同じ時計で判定します。
- 1年の能力変化は「基準寿命 ÷ 種族寿命」倍し、端数をその確率で整数に繰り上げます。
  自然衰弱は中年期から始まり、基準年の確率 `p` を、暦年の長さ `t` に対して
  `1 - (1 - p) ** (t * 基準寿命 / 種族寿命)` に変換します。衰弱は死亡そのものではありません。
  出産は夫婦ごとに「基準寿命 ÷ 両親の平均寿命」で抽選の重みを補正します。
  候補数に比例して出産枠を増やさず、夫婦間の選択にも同じ重みを使います。

## 誕生からの進行

生まれた子の名前と素質には実際に継いだ種族を使います。親由来の職業名は残しますが、
職能と語学はまだ空です。年末にその場にいる生存中の親の言葉を少しずつ覚えます。
離れていた年の学習分を後から補うことはありません。見習い期から成人の年までの間に、
同席する親の得意技能を一つだけレベル1で習得できます。履歴には教えた親と技能が残ります。
親と子の自動同行はありません。

## 文化と婚姻

`world_definition.cultures` の名前をそのまま使い、必要な文化だけに `culture_rules` を追加できます。
新規の標準世界は `content/aethoria_customs.py` で25地点と9文化を対応させています。
異種族間の婚姻を認め、直系・きょうだい・おじおばと甥姪・いとこを双方の慣習で除外します。
村ごとの差はまだ設けていません。配偶者の死亡後も過去の縁を表示し、現役の夫婦とは区別します。
自動出産の対象は互いを配偶者として登録した生存者の組に限ります。
以下は既存の地点を持つバンドルに加える設定例です。

```json
{
  "cultures": ["Lake Folk", "Hill Folk"],
  "culture_rules": [
    {
      "culture_key": "lake_folk",
      "home_site_ids": ["loc_the_grey_pass"],
      "allow_cross_race": true,
      "excluded_relations": ["lineal", "siblings", "avuncular", "first_cousins"]
    },
    {"culture_key": "hill_folk", "allow_cross_race": false}
  ]
}
```

- 文化キーは `culture_entries()` のキー。人物に `culture_key` を明示でき、空欄なら新規登録時の
  居住地（なければ現在地）の設定を使います。一つの地点に複数の既定文化は指定できません。
  旅や移住で所属は変わりません。旧セーブに所属のない人は未設定のままです。
- 子は親の文化が一つならそれを継ぎ、二つなら出生地の文化を優先します。その土地に指定が
  なければ親の文化キーを並べてシミュレーションの乱数で選びます。両親とも未設定なら登録時と同じです。
- 成長段階の条件に加え、双方の慣習を満たす未婚者だけが交際候補です。異種族間は既定で許可され、
  続柄の除外も既定は空です。規則がある世界で候補が尽きた時は同席する既婚の二人の記念日だけが
  代わりに選ばれます。新しい規則で既存の婚姻や出産を取り消すことはありません。
- 続柄は[家系図](kinship.md)と同じ記録から、直系を優先し、最も近い確認済み共通祖先に
  基づいて判定します。順に直系、きょうだい（片親のみ共通でも該当）、おじ・おばと甥・姪、
  いとこです。家系図の二人の比較に制約の理由が出ます。未確認の記録があれば血縁を見落とす
  可能性があります。設定を省くと従来の抽選と保存項目を保ちます。

## 検証する

```bash
python -m pytest -q tests/test_life_stages.py tests/test_lifecycle_audit.py tests/test_culture_rules.py
python -m scripts.lifecycle_audit --years 40 --legacy
python -m scripts.lifecycle_audit --years 40
python -m scripts.lifecycle_audit --years 150
python scripts/quality_gate.py playtest
```

既定シードは7・14・42です。監査は戦闘、交際、婚姻、出産した両親、遠征の隊長と同行者を、
履歴が圧縮される前の**実行時の満年齢**で数えます。`participants` は件数ではなく延べ人数です。
`below_maturity` は未成年、`under_twelve` は一律12歳未満です。基準寿命ありで未成年参加が
あれば終了コード1です。保存して読み直し、設定・ID・種族・職業・年齢・技能・語学・能力・生死・
配偶者を照合します。総合的なセーブ互換性の検査は別途フルテストを実行してください。
`survey` は敏捷50から中年期だけを40回再生した平均と、体力50固定で最初の自然衰弱が
累積50%に届く寿命比を示します。ゲーム内の平均死亡年齢ではありません。
