# Security

Pixeliate runs workflows and a local job runner, and can drive cloud providers with your own keys.

To report a vulnerability, **do not open a public issue**: use a private security advisory:
https://github.com/Chamawix/pixeliate/security/advisories/new (Security tab > Report a vulnerability). Expect an answer within a week.

Things worth reporting: a workflow or gallery entry that executes code outside ComfyUI's own nodes, a way to read or
write files outside the project and user folders, a key or token written to a log or a package, an unsafe default
in the job runner.

Keep your keys out of workflows: the gallery checker refuses files that contain one.
