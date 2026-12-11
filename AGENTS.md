# Repository Guidelines

## Project Structure

Microflix has no application code yet. This guide is the only project file. Source code, tests, and assets have no assigned directories. When adding the first component, update this section with its entry point, the location of its tests, and any assets it loads. Use paths relative to the repository root.

## Local Development

The repository has no dependency manifest, build script, or local run command. When introducing a toolchain, document its prerequisites and the exact commands to install dependencies, start the component, and build it. Verify the instructions from a fresh checkout so another contributor can follow them.

## Coding Style and Tests

No language, indentation style, formatter, or test framework has been selected. With the first implementation, record the file naming pattern and indentation used. If you introduce a formatter or linter, include its configuration and invocation alongside the code.

For a behavior change, explain how to verify the result. Once automated tests are available, document their naming pattern and how to run both a single test and the full suite. There is currently no coverage threshold.

## Commits and Pull Requests

There is no commit history to establish a message convention. Use a short imperative subject that names the change, such as `Document local setup`. In a pull request, explain the purpose of the change and list the checks you ran. Link a related issue when one exists and include a screenshot when it helps reviewers assess a visual change.
