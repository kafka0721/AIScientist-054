<h1 align="center">🍪 Examples & Recipes</h1>

<h3 align="center">Customize your imaging_scientist — harness it, make it yours.</h3>

| Example                                                     | Description                                                                     |
|------------------------------------------------------------|---------------------------------------------------------------------------------|
| [Survey literature](https://github.com/WitAIScientist/WitAIScientist/tree/main/docs/examples/survey-literature#literature-survey)   | Run imaging_scientist with the `paper-navigator` skill to produce a bilingual, conference-grade literature survey |


| Recipe                                                     | Description                                                                     |
|------------------------------------------------------------|---------------------------------------------------------------------------------|
| [macOS 24/7 Deployment](https://github.com/WitAIScientist/WitAIScientist/blob/main/docs/recipes/deployment-macos-24h.md#running-witaiscientist-247-on-macos-telegram-bot--stt--ccproxy)   | Run imaging_scientist as an always-on service on macOS with OAuth + Telegram + STT   |

## Contributing a Recipe

See the [Contributing Guide](../CONTRIBUTING.md) for general guidelines. When adding a new recipe:

- **Use `ImagingSci` CLI** — recipes should work with `ImagingSci serve`, `ImagingSci config`, or `ImagingSci onboard`
- **Pin dependencies** — specify imaging_scientist extras (e.g., `pip install -e ".[telegram,stt]"`)
- **Include a README** with clear setup and usage instructions
- **Keep it focused** — each recipe should demonstrate one deployment or integration scenario
- **Add to the table** above so others can discover it
