"""Optional read-only, guild-scoped Atlas commands."""

import os
from pathlib import Path

from atlas_discord import accuracy_text, forecast_event
from oracle_feed import ASSETS
from oracle_jsonl import Journal, prediction_id, utc_now
from oracle_storage import open_ledger, settings


def reply(command, asset, ledger, journal, now):
    if asset not in ASSETS:
        return "Choose BTC, ETH, SOL or XRP."
    if command in ("kalshi", "bloodhunt", "status"):
        with journal.open():
            key = "kalshi:" + asset if command == "kalshi" else command
            item = journal.entries.get(key)
            feeds = {name: value for name, value in journal.entries.items() if name.startswith("feed:")}
        if command == "status":
            workers, _ = ledger.health()
            active = sum((now - row["heartbeat_at"]).total_seconds() < 90 for row in workers)
            lines = [f"Active collectors · {active}"]
            for name, value in sorted(feeds.items()):
                status = "healthy" if value["healthy"] else "connection issue"
                lines.append(f"{name.removeprefix('feed:')} · {status} · changed {value['at']}")
            return "\n".join(lines)
        if not item:
            return "The collector has not received a snapshot."
        if command == "kalshi":
            return (f"Last alerted Kalshi quote · {item['at']}\n"
                    f"{item['ticker']} · YES {item['bid']:.1%} bid / {item['ask']:.1%} ask")
        return f"Last public BLOODHUNT paper scan · {item['at']}\n{item['status']} · {item['new_trades']} simulated orders"

    rows = ledger.history(asset)
    if command == "accuracy":
        return f"**Oracle accuracy · {asset}-USD**\n{accuracy_text(rows, now)}"
    if not rows:
        return f"No official {asset}-USD forecasts have been recorded."
    if command == "oracle":
        row = rows[-1]
        result = forecast_event(row, resolved=row["resolved_at"] is not None)[1]
        return f"**{result['title']}**\n{result['description']}\n{result['footer']['text']}"
    return "\n".join(
        f"`{prediction_id(asset, row['issued_at'], row['target_at'])}` · "
        f"P(up) {row['probability_up']:.1%} · "
        f"{'pending' if row['resolved_at'] is None else 'unverifiable' if row['actual_usd'] is None else 'verified'}"
        for row in reversed(rows[-8:])
    )


def create_bot(ledger, journal, guild_id):
    import asyncio
    import discord
    from discord import app_commands

    guild = discord.Object(id=guild_id)

    class AtlasClient(discord.Client):
        async def setup_hook(self):
            await tree.sync(guild=guild)

    client = AtlasClient(intents=discord.Intents.none(), allowed_mentions=discord.AllowedMentions.none())
    tree = app_commands.CommandTree(client)

    async def respond(interaction, name, asset="BTC"):
        if interaction.guild_id != guild_id:
            await interaction.response.send_message("Atlas commands are restricted to the configured server.",
                                                    ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            message = await asyncio.to_thread(reply, name, asset.upper().strip(), ledger, journal, utc_now())
        except Exception:
            message = "Atlas storage is temporarily unavailable."
        await interaction.followup.send(message[:1950], ephemeral=True,
                                        allowed_mentions=discord.AllowedMentions.none())

    @tree.command(guild=guild, description="Latest official Oracle forecast")
    async def oracle(interaction: discord.Interaction, asset: str = "BTC"):
        await respond(interaction, "oracle", asset)

    @tree.command(guild=guild, description="Daily, weekly and lifetime Oracle accuracy")
    async def accuracy(interaction: discord.Interaction, asset: str = "BTC"):
        await respond(interaction, "accuracy", asset)

    @tree.command(guild=guild, description="Most recent Kalshi alert quote")
    async def kalshi(interaction: discord.Interaction, asset: str = "BTC"):
        await respond(interaction, "kalshi", asset)

    @tree.command(guild=guild, description="Most recent public BLOODHUNT paper scan")
    async def bloodhunt(interaction: discord.Interaction):
        await respond(interaction, "bloodhunt")

    @tree.command(guild=guild, description="Collector health and market feed status")
    async def status(interaction: discord.Interaction):
        await respond(interaction, "status")

    @tree.command(guild=guild, description="Recent official Oracle forecast IDs")
    async def history(interaction: discord.Interaction, asset: str = "BTC"):
        await respond(interaction, "history", asset)

    return client, tree


def main():
    token, guild = os.environ.get("ATLAS_DISCORD_BOT_TOKEN"), os.environ.get("ATLAS_DISCORD_GUILD_ID", "")
    root = os.environ.get("ATLAS_DISCORD_STATE_DIR") or os.environ.get("ATLAS_ORACLE_DATA_DIR")
    config = settings()
    if not token or not guild.isdecimal() or not root or not config:
        raise SystemExit("Configure the Discord bot token, guild ID, and persistent Atlas storage.")
    try:
        journal = Journal(Path(root) / "discord-state.jsonl")
        client, _ = create_bot(open_ledger(config), journal, int(guild))
        client.run(token, log_handler=None)
    except ImportError:
        raise SystemExit("Install requirements-discord.txt to enable bot commands.") from None
    except Exception:
        raise SystemExit("The Discord bot could not start. Check its credentials and storage.") from None


if __name__ == "__main__":
    main()
