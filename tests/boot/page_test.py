"""Look at the first boot page: complete, and with our name in every language."""

import asyncio
import json
import re
import sys

import aiohttp


async def main(url: str) -> int:
    """Download the page and everything it needs."""
    async with aiohttp.ClientSession() as session:
        for _ in range(30):
            try:
                async with session.get(url) as response:
                    page = await response.text()
                break
            except aiohttp.ClientError:
                await asyncio.sleep(1)
        else:
            print("the page does not answer")
            return 1

        problems = []
        if "<title>Power Pilot</title>" not in page:
            problems.append(f"title: {re.findall('<title>.*?</title>', page)}")
        files = set(re.findall(r'"(/(?:static|frontend_\w+)/[^"]+)"', page))
        scripts = ""
        for file in sorted(files):
            async with session.get(url + file) as response:
                if response.status != 200:
                    problems.append(f"{file}: {response.status}")
                elif file.endswith(".js"):
                    scripts += await response.text()
        if not any(file.endswith(".js") for file in files):
            problems.append("the page loads no script")
        # The page talks to the Supervisor through this server
        async with session.get(f"{url}/api/") as response:
            if response.status != 401:
                problems.append(f"/api/: {response.status}")

        # The languages and their files are in the script
        languages = dict(
            re.findall(r'"?([a-z]{2}(?:-\w+)?)"?:\{[^{}]*?"?hash"?:"(\w+)"', scripts)
        )
        for language in ("nl", "fr", "de"):
            if language not in languages:
                problems.append(f"no translation for {language}")
                continue
            file = f"/static/translations/{language}-{languages[language]}.json"
            async with session.get(url + file) as response:
                text = json.dumps(
                    await response.json(content_type=None), ensure_ascii=False
                )
            if "Power Pilot" not in text or re.search(r"Nabu ?Casa", text):
                problems.append(f"{file}: not with our name")

    for problem in problems:
        print(f"  FAIL {problem}")
    if not problems:
        print(f"  ok   page, {len(files)} files, translations for nl, fr and de")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1])))
