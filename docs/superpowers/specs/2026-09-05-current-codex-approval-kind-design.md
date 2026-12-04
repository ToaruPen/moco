# 現行 Codex の command approval kind 対応

## 対応範囲

Codex は日々更新されるため、moco は後方互換を持たない。対象は、この Mac に入っている現行の
Codex（Homebrew の `codex-cli 0.171.0` と、ChatGPT.app 同梱の `0.173.0-alpha.4.1`）だけである。
旧 build だけが生成する schema の形は受け入れず、新旧の形を併存させない。version は検証記録で
あり、実装の許可リストや executable の固定には使わない。

二つの現行 build は、approval の params と response の8文書をバイト単位で同一に生成する。

## 生成される契約

`CommandExecutionRequestApprovalParams.kind` は optional である。`kind` は他の制約を持たない
単一の `allOf` で `CommandExecutionApprovalKind` を参照し、`default: command` を伴う。参照先は、
制約のない string enum 分岐 `["command", "writeStdin"]` と `["humanCommand"]` からなる `oneOf` である。

| 項目 | 生成 schema の意味 | moco の扱い |
| --- | --- | --- |
| `kind: command` | コマンド実行の承認 | 実際の command、cwd、reason を既存 Reviewer に提示 |
| `kind: writeStdin` | 既存端末への入力の承認 | 対象端末と入力の効果を説明できないため、公開前に拒否 |
| `kind: humanCommand` | managed checkpoint の人による判断 | moco は `requiredHumanApproval` を宣言しないため届かない前提。届いても公開前に拒否 |
| `kind` の省略 | default は `command` | コマンド承認として扱う |
| 上記以外の kind の形・値・default | 現行の契約ではない | profile を作らず、command approval を adaptable にしない |

## 境界での判定

- `kind` の schema は、他の制約を持たない単一 `allOf` wrapper と、その参照先の `oneOf` の組だけを
  受け入れる。`oneOf` の各分岐は制約のない string enum で、分岐どうしの値は重ならず、和集合は
  型付き語彙 `CommandApprovalKind` の3値と一致しなければならない。wrapper のない enum、
  単一の enum にまとめた語彙、`humanCommand` を欠く語彙、nullable、別型、説明できない合成
  schema は受け入れない。
- 明記された default が `command` と異なれば profile を作らない。`$ref` の併記項目と途中の参照先、
  `allOf` 内、`oneOf` の各分岐も解決前に検査し、default が参照解決で捨てられて通常コマンドへ
  誤分類されることを防ぐ。
- approval family は、現行 build が宣言するメンバー集合と完全に一致する場合だけ profile にする。
  `kind`、`startedAtMs`、`availableDecisions`、範囲を広げるメンバーのどれかを欠く build は読まない。
  decision の候補（`availableDecisions`）を宣言するのは新しい command family だけである。
- legacy family（`execCommandApproval`、`applyPatchApproval`）の拒否は
  `{"denied": {"rejection": ""}}` だけで答える。平文字列の `denied` を綴る response schema は読まない。
- payload 全体の既存検証後、`command` 以外の kind（`writeStdin`、`humanCommand`）は scope error
  にする。コマンド風のテキストや cwd があっても通常コマンドの承認へ変換しない。Reviewer の
  pending 件数も増やさない。
- command・cwd の説明、thread/turn/item の相関、Reviewer による一回限りの
  accept/decline/cancel は既存契約を維持する。自動承認は加えない。
- additional permissions、別 environment、network context、policy amendment は absent/null のみ
  許可する。file approval の path・操作説明にも変更はない。

新しい入力値は schema → adapter → broker の順で検査し、未知値や説明できない action が
Reviewer 公開、許可応答、ログへの payload 出力へ進まないようにする。

## 検証

- `just contract-codex` は、未設定時に解決される ChatGPT.app 同梱の Codex と、PATH 上の別 build の
  両方に対して、approval family、broker 登録、Agent event、Realtime start を検査する。
- 合成 schema の unit test は、現行の形を受け入れることと、旧 build だけが生成した形
  （`{command, writeStdin}` だけの語彙、wrapper のない enum、平文字列の `denied`、メンバーの欠落）を
  fail-closed にすることを固定する。
