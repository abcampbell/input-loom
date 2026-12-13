# Security and privacy

Do not disclose API keys, passwords, access tokens, personal data, private datasets or internal infrastructure details in public issues or pull requests. Use this repository's private vulnerability-reporting feature when available.

Keep inputs, generated records and local model configurations outside version control. The default ignore rules cover common experiment stores, data directories and credential files; they cannot recognize every private filename or every secret.

The data scout does not execute repository scripts. The optional model adviser receives inventory metadata and filenames, which may themselves be private. Hosted processing requires an explicit invocation flag. Review the selected inputs and the chosen provider's terms before sending data.

There are no bundled CI workflows, deployment credentials or production infrastructure settings. Adding automation requires a separate review of permissions, data handling and secrets.
