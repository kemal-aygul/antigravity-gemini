# antigravity-gemini

Use Google Antigravity's Gemini models and agents as subagents inside [Claude Code](https://claude.com/claude-code).

Claude stays the orchestrator. When you want a Gemini model to do part of the work (a second opinion, a review, research, a calculation), Claude hands that task to the Antigravity CLI (`agy`) on your own machine and gets the result back. Every user signs in with their own Google account; nothing is shared between users.

*Türkçe özet aşağıda.*

## What's inside

| Part | What it does |
|---|---|
| MCP server `antigravity` | Wraps the local `agy` CLI with four tools: `list_antigravity_models`, `list_antigravity_agents`, `run_antigravity_agent`, `get_antigravity_usage` (remaining quota) |
| Subagent `antigravity` | A light wrapper that delegates a task to Antigravity and returns a compact handoff |
| Subagents `gemini-neon`, `gemini-carbon`, `gemini-hydrogen` | One subagent per Gemini 4 family. Their descriptions carry capability and cost figures, so Claude can pick the right one by task difficulty |
| Skill `gemini-delegate` | Tells Claude when and how to delegate, and which Gemini model/effort to choose |
| Command `/antigravity-gemini:setup` | Checks the requirements and installs the missing ones after you confirm |
| Command `/antigravity-gemini:agy-check` | Checks the whole setup end to end with a real Gemini call |
| Start-up check | At each Claude Code start, tells Claude if a requirement is missing (silent when all is well) |

## Requirements

Full list with official install commands: [REQUIREMENTS.md](plugins/antigravity-gemini/REQUIREMENTS.md). In short:

1. **Claude Code** and **Git**
2. **uv**: starts the MCP server and installs Python and its dependency by itself
3. **Antigravity CLI (`agy`)**
4. **Sign-in to Antigravity**, which only you can do: run `agy` once in a terminal

`/antigravity-gemini:setup` installs 2 and 3 for you (it asks first) and walks you through 4.

## Install

**Easiest:** paste the prompt from [INSTALL-PROMPT.md](INSTALL-PROMPT.md) into a new Claude Code session; Claude installs and checks everything, asking you before each install.

Or by hand, in Claude Code:

```
/plugin marketplace add kemal-aygul/antigravity-gemini
/plugin install antigravity-gemini@antigravity-gemini
/antigravity-gemini:setup
```

Restart Claude Code when setup asks you to, then run:

```
/antigravity-gemini:agy-check
```

## Use

Just ask Claude, for example:

- "Ask Gemini (hydrogen, medium) to review this function."
- "Get a second opinion from Gemini on this plan."
- "Run these three checks in parallel on Gemini 4 Neon."
- "List the Antigravity models I can use."
- "How much Gemini quota do I have left?"

## Model notes

Gemini 4 model IDs look like `gemini-4-<family>-<effort>` (families: Neon, Carbon, Hydrogen). The exact list depends on your account; Claude checks it with `list_antigravity_models`. See [the skill](plugins/antigravity-gemini/skills/gemini-delegate/SKILL.md) for each family's capability, cost and best use, with Claude models on the same benchmark for comparison.

Gemini 4 Argon and Gemini 3.8 Flash were removed from Antigravity on 2026-11-30; version 0.6.0 removed the `gemini-argon` subagent.

Plans: Hydrogen works on every Google AI plan, including Free; Neon and Carbon need a paid Google AI Pro or Ultra plan (Neon is also on Gemini Enterprise). Google Workspace accounts do not include Antigravity; sign in with a personal Google account or a Google Cloud project.

## Safety

By default Gemini runs with Antigravity's sandbox on and without permission to edit files. Claude turns on file editing only when you ask for it.

## Terms of use

Your use of Antigravity through this plugin falls under the [Google Antigravity Terms of Service](https://antigravity.google/terms/). As of 2026-12-01 they allow running the unmodified Antigravity harness through its supported interfaces, including calling it as a tool or subagent from another harness, using the Antigravity CLI in headless mode, and extending it with MCP servers and plugins. That is how this plugin works: it starts the official `agy` CLI and never reads or reuses Antigravity's OAuth tokens.

The terms forbid:
- using Antigravity credentials or tokens in other software;
- modifying or bypassing the Antigravity runtime, or using it as a raw model proxy for another agent loop or inference backend;
- sharing, pooling or reselling one account's entitlements among several users.

To stay clearly within them, give Gemini real agent tasks: reading files, writing output files, reviewing code. Do not run high-volume loops of short "no tools, just answer" prompts as a cheap model API, and keep your account to yourself. Violations can suspend your Antigravity access, with an appeal path to have it re-enabled; the terms say this does not affect the rest of your Google account.

Google may use what you send to improve its products, and its reviewers may read it. You can turn that use off in Antigravity's settings, but do not send confidential material either way.

This summary is not legal advice; the terms themselves govern and may change.

## Update / remove

Update, then restart Claude Code so the new version loads:

```
/plugin marketplace update antigravity-gemini
/plugin update antigravity-gemini@antigravity-gemini
```

Remove:

```
/plugin uninstall antigravity-gemini@antigravity-gemini
```

---

## Türkçe özet

Bu plugin, Claude Code içinden Google Antigravity'deki Gemini modellerini ve ajanlarını alt ajan olarak kullanmanızı sağlar. Her kullanıcı kendi Google hesabıyla giriş yapar.

**Gerekenler:** Git, uv, Antigravity CLI (`agy`) ve Antigravity'ye giriş (kişisel Google hesabı ya da Google Cloud projesi; Google Workspace hesapları Antigravity'yi kapsamaz). Tam liste ve resmî kurulum komutları [REQUIREMENTS.md](plugins/antigravity-gemini/REQUIREMENTS.md) dosyasında.

**En kolay yol:** [INSTALL-PROMPT.md](INSTALL-PROMPT.md) dosyasındaki promptu yeni bir Claude Code oturumuna yapıştırın; Claude her kurulumdan önce onay alarak her şeyi kurar ve kontrol eder.

**Elle kurulum (Claude Code içinde):**

```
/plugin marketplace add kemal-aygul/antigravity-gemini
/plugin install antigravity-gemini@antigravity-gemini
/antigravity-gemini:setup
```

`setup` komutu eksikleri bulur, onayınızı alıp Git, uv ve `agy`'yi kurar. Girişi siz yaparsınız: terminalde bir kez `agy` çalıştırın. Ardından Claude Code'u yeniden başlatıp `/antigravity-gemini:agy-check` ile test edin. Sonra Claude'a "Bu fonksiyonu Gemini'ye inceletir misin?" gibi isteklerde bulunabilirsiniz. Kalan Gemini kotanızı görmek için "Gemini kotam ne durumda?" diye sorabilirsiniz. Güncellemek için `/plugin marketplace update antigravity-gemini` ve `/plugin update antigravity-gemini@antigravity-gemini` komutlarını çalıştırıp Claude Code'u yeniden başlatın.

**Alt ajanlar:** Her Gemini 4 ailesi için bir alt ajan gelir: `gemini-neon` (zor işler), `gemini-carbon` (Neon'a alternatif) ve `gemini-hydrogen` (hızlı ve rutin işler). Hydrogen tüm planlarda (ücretsiz dahil) çalışır; Neon ve Carbon için ücretli Google AI Pro veya Ultra gerekir (Neon, Gemini Enterprise'da da var). Açıklamalarında yetenek ve maliyet bilgisi olduğu için Claude, işin zorluğuna göre uygun olanı seçebilir.

**Kullanım koşulları:** Antigravity'nin [kullanım koşulları](https://antigravity.google/terms/) (1 Aralık 2026 itibarıyla) değiştirilmemiş Antigravity'yi başka bir harness'ten alt ajan olarak çağırmaya ve CLI'ı headless modda kullanmaya açıkça izin veriyor. Bu plugin de tam olarak bunu yapıyor. Yasak olanlar:
- Antigravity token'larını başka yazılımlarda kullanmak.
- Antigravity'yi başka bir ajan döngüsü için çıplak model API'si gibi kullanmak.
- Tek hesabın haklarını birden fazla kişiyle paylaşmak.

Gemini'ye gerçek görevler verin. Döngüde binlerce kısa "araç kullanma, sadece cevapla" çağrısı yapmayın. İhlalde yalnızca Antigravity erişimi askıya alınabilir ve yeniden açılması için itiraz yolu vardır; koşullara göre Google hesabınızın geri kalanı etkilenmez. Google gönderilen içeriği ürünlerini geliştirmek için kullanabilir ve inceleme ekipleri okuyabilir. Bu kullanımı ayarlardan kapatabilirsiniz, ama gizli belge göndermeyin. Bu özet hukuki görüş değildir; geçerli olan koşulların kendisidir.

## Changes

See [CHANGELOG.md](CHANGELOG.md).

## License

MIT
