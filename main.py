import json
import os
import discord
from discord import app_commands
from discord.ext import commands
import dotenv
from dotenv import load_dotenv
from pathlib import Path
load_dotenv()

# ====== EDIT THESE ======
GUILD_ID = 1526024162768846988  # your guild ID (int)
PING_ID = 1526074380424052777  # fixed user/role ID to ping
# =========================
data_dir = Path(os.getenv("data_file", "/data"))
data_dir.mkdir(parents=True, exist_ok=True)

STAFF_FILE = data_dir / "staff.json"
TICKETS_FILE = data_dir / "tickets.json"

# ---------- SIMPLE STORAGE HELPERS ----------
if not os.path.exists(STAFF_FILE):
    with open(STAFF_FILE, "w", encoding="utf-8") as f:
        json.dump([], f)

if not os.path.exists(TICKETS_FILE):
    with open(TICKETS_FILE, "w", encoding="utf-8") as f:
        json.dump({"next_id": 1, "tickets": {}}, f)


def read_staff():
    try:
        with open(STAFF_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def write_staff(data):
    with open(STAFF_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def read_tickets():
    try:
        with open(TICKETS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"next_id": 1, "tickets": {}}


def write_tickets(data):
    with open(TICKETS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


# ---------- BOT SETUP ----------
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents)


# ---------- MAIN PANEL VIEW (Support / Report / Appeal / Partnership) ----------
class TicketPanelView(discord.ui.View):
    def __init__(self, ticket_category: str):
        super().__init__(timeout=None)
        self.ticket_category = ticket_category  # discord category name

    async def create_ticket(self, interaction: discord.Interaction, ticket_type: str):
        await interaction.response.defer(ephemeral=True)

        guild = interaction.guild
        member = interaction.user
        category_name = self.ticket_category or "Tickets"

        # find or create category (case-insensitive)
        category = None
        for c in guild.categories:
            if c.name.lower() == category_name.lower():
                category = c
                break

        if category is None:
            try:
                category = await guild.create_category(name=category_name)
            except Exception:
                return await interaction.followup.send(
                    "Failed to create/find ticket category.", ephemeral=True
                )

        # ticket ID
        store = read_tickets()
        ticket_id = store["next_id"]
        store["next_id"] += 1

        ticket_type_slug = {
            "support": "support",
            "report": "report",
            "appeal": "appeal",
            "partner": "partner",
        }.get(ticket_type, "ticket")

        channel_name = f"{ticket_type_slug}-{ticket_id}-unclaimed"

        staff_ids = read_staff()
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            member: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            ),
            guild.me: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, manage_channels=True, read_message_history=True
            ),
        }
        for sid in staff_ids:
            staff_member = guild.get_member(int(sid))
            if staff_member:
                overwrites[staff_member] = discord.PermissionOverwrite(
                    view_channel=True, send_messages=True, read_message_history=True
                )

        try:
            ticket_channel = await guild.create_text_channel(
                name=channel_name,
                category=category,
                overwrites=overwrites,
            )
        except Exception:
            return await interaction.followup.send(
                "Failed to create ticket channel.", ephemeral=True
            )

        # store ticket info
        store["tickets"][str(ticket_channel.id)] = {
            "id": ticket_id,
            "owner_id": member.id,
            "type": ticket_type,  # support/report/appeal/partner
            "category_name": category_name,
            "claimed_by": None,
            "closed_by": None,
        }
        write_tickets(store)

        # Ticket message in the ticket channel
        pretty_type = {
            "support": "Support",
            "report": "Report / Dispute",
            "appeal": "Appeal",
            "partner": "Partnership",
        }.get(ticket_type, "Ticket")

        embed = discord.Embed(
            title=f"{pretty_type} Ticket #{ticket_id}",
            description=(
                f"Thanks for reaching out, {member.mention}!\n\n"
                f"A member of our **{pretty_type}** team will be with you shortly. "
                f"Please describe your issue in as much detail as possible.\n\n"
                f"Category: {pretty_type}"
            ),
            colour=discord.Colour.from_str("#00b894"),
        )
        view = TicketControlView()
        await ticket_channel.send(content=f"{member.mention}", embed=embed, view=view)

        # ping fixed ID when ticket opens
        await ticket_channel.send(
            f"<@{PING_ID}> {member.mention} opened a {pretty_type} ticket."
        )

        await interaction.followup.send(
            f"Ticket created: {ticket_channel.mention}", ephemeral=True
        )

    @discord.ui.button(
        label="Support",
        style=discord.ButtonStyle.primary,
        custom_id="bsn_ticket_support",
    )
    async def support_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.create_ticket(interaction, "support")

    @discord.ui.button(
        label="Report / Dispute",
        style=discord.ButtonStyle.danger,
        custom_id="bsn_ticket_report",
    )
    async def report_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.create_ticket(interaction, "report")

    @discord.ui.button(
        label="Appeal",
        style=discord.ButtonStyle.secondary,
        custom_id="bsn_ticket_appeal",
    )
    async def appeal_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.create_ticket(interaction, "appeal")

    @discord.ui.button(
        label="Partnership",
        style=discord.ButtonStyle.success,
        custom_id="bsn_ticket_partner",
    )
    async def partner_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.create_ticket(interaction, "partner")


# ---------- TICKET CONTROL VIEW (Claim / Ping Staff / Close) ----------
class TicketControlView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    def _get_ticket(self, channel_id: int):
        store = read_tickets()
        return store, store["tickets"].get(str(channel_id))

    @discord.ui.button(
        label="Claim",
        style=discord.ButtonStyle.success,
        custom_id="bsn_ticket_claim",
    )
    async def claim_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        store, ticket = self._get_ticket(interaction.channel_id)
        if ticket is None:
            return await interaction.response.send_message(
                "This channel is not a ticket.", ephemeral=True
            )

        guild = interaction.guild
        channel = interaction.channel
        claimer = interaction.user
        owner = guild.get_member(ticket["owner_id"])

        if ticket["claimed_by"] is not None and ticket["claimed_by"] != claimer.id:
            return await interaction.response.send_message(
                "This ticket is already claimed.", ephemeral=True
            )

        # update claim info
        ticket["claimed_by"] = claimer.id
        write_tickets(store)

        # update channel name to ...-claimed
        parts = channel.name.split("-")
        if parts and parts[-1] == "unclaimed":
            parts[-1] = "claimed"
            try:
                await channel.edit(name="-".join(parts))
            except Exception:
                pass

        # permissions: only owner + claimer + bot can send
        overwrites = channel.overwrites
        everyone = guild.default_role

        overwrites[everyone] = discord.PermissionOverwrite(view_channel=False)
        overwrites[guild.me] = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True, manage_channels=True
        )
        if owner:
            overwrites[owner] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            )
        overwrites[claimer] = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True
        )

        # other staff: view only, no send
        staff_ids = read_staff()
        for sid in staff_ids:
            member = guild.get_member(int(sid))
            if member and member not in (owner, claimer):
                overwrites[member] = discord.PermissionOverwrite(
                    view_channel=True, send_messages=False, read_message_history=True
                )

        await channel.edit(overwrites=overwrites)

        await interaction.response.send_message(
            f"{claimer.mention} has claimed this ticket.", ephemeral=False
        )

    @discord.ui.button(
        label="Ping Staff",
        style=discord.ButtonStyle.primary,
        custom_id="bsn_ticket_pingstaff",
    )
    async def ping_staff_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        store, ticket = self._get_ticket(interaction.channel_id)
        if ticket is None:
            return await interaction.response.send_message(
                "This channel is not a ticket.", ephemeral=True
            )

        user = interaction.user
        # fixed ping
        await interaction.channel.send(
            f"<@{PING_ID}> {user.mention} Needs your help."
        )
        await interaction.response.send_message("Staff pinged.", ephemeral=True)

    @discord.ui.button(
        label="Close",
        style=discord.ButtonStyle.danger,
        custom_id="bsn_ticket_close",
    )
    async def close_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        store, ticket = self._get_ticket(interaction.channel_id)
        if ticket is None:
            return await interaction.response.send_message(
                "This channel is not a ticket.", ephemeral=True
            )

        guild = interaction.guild
        channel = interaction.channel
        closer = interaction.user

        ticket["closed_by"] = closer.id
        write_tickets(store)

        # Gather transcript info
        messages = []
        async for msg in channel.history(limit=None, oldest_first=True):
            messages.append(msg)
        total_messages = len(messages)

        # Count messages per user (non-bot)
        user_counts = {}
        for msg in messages:
            if msg.author.bot:
                continue
            user_counts[msg.author.id] = user_counts.get(msg.author.id, 0) + 1

        owner = guild.get_member(ticket["owner_id"])
        claimer = guild.get_member(ticket["claimed_by"]) if ticket["claimed_by"] else None

        # Create / get ticket-transcripts channel (staff only)
        transcripts = discord.utils.get(guild.text_channels, name="ticket-transcripts")
        staff_ids = read_staff()
        if transcripts is None:
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False),
                guild.me: discord.PermissionOverwrite(
                    view_channel=True, send_messages=True, read_message_history=True, manage_channels=True
                ),
            }
            for sid in staff_ids:
                member = guild.get_member(int(sid))
                if member:
                    overwrites[member] = discord.PermissionOverwrite(
                        view_channel=True, send_messages=True, read_message_history=True
                    )
            transcripts = await guild.create_text_channel(
                "ticket-transcripts", overwrites=overwrites
            )

        pretty_type = {
            "support": "Support",
            "report": "Report / Dispute",
            "appeal": "Appeal",
            "partner": "Partnership",
        }.get(ticket["type"], "Ticket")

        # Build transcript embed (red)
        embed = discord.Embed(
            title=f"Ticket #{ticket['id']} Closed",
            colour=discord.Colour.red(),
        )
        embed.add_field(
            name="Ticket Owner",
            value=owner.mention if owner else "Unknown",
            inline=False,
        )
        embed.add_field(
            name="Ticket Name",
            value=f"#{channel.name}",
            inline=False,
        )
        embed.add_field(
            name="Category",
            value=pretty_type,
            inline=False,
        )
        embed.add_field(
            name="Claimed By",
            value=claimer.mention if claimer else "Unclaimed",
            inline=False,
        )
        embed.add_field(
            name="Closed By",
            value=closer.mention,
            inline=False,
        )
        embed.add_field(
            name="Messages",
            value=str(total_messages),
            inline=False,
        )

        # Users in Transcript
        if user_counts:
            lines = []
            for uid, count in user_counts.items():
                member = guild.get_member(uid)
                if member:
                    lines.append(f"{count} - {member.mention} - {member.name}")
            embed.add_field(
                name="Users in Transcript",
                value="\n".join(lines),
                inline=False,
            )

        await transcripts.send(embed=embed)

        await interaction.response.send_message(
            "Ticket closed. Transcript has been logged.", ephemeral=True
        )

        # delete channel
        await channel.delete()

        # remove from storage
        store = read_tickets()
        store["tickets"].pop(str(channel.id), None)
        write_tickets(store)


# ---------- DELETE MESSAGES FROM NON OWNER/CLAIMER WHEN CLAIMED ----------
@bot.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return
    await bot.process_commands(message)

    if not isinstance(message.channel, discord.TextChannel):
        return

    store = read_tickets()
    ticket = store["tickets"].get(str(message.channel.id))
    if not ticket:
        return

    # Only enforce if claimed
    claimer_id = ticket.get("claimed_by")
    if not claimer_id:
        return

    owner_id = ticket["owner_id"]
    if message.author.id not in (owner_id, claimer_id):
        try:
            await message.delete()
        except Exception:
            pass


# ---------- EVENTS & SLASH COMMANDS ----------
@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} (ID: {bot.user.id})")
    try:
        if GUILD_ID:
            synced = await bot.tree.sync(guild=discord.Object(id=GUILD_ID))
        else:
            synced = await bot.tree.sync()
        print(f"Synced {len(synced)} command(s).")
    except Exception as e:
        print("Sync error:", e)


@bot.tree.command(
    name="add_user",
    description="Add a user as ticket staff",
    guild=discord.Object(id=GUILD_ID) if GUILD_ID else None,
)
@app_commands.describe(user="User to add as ticket staff")
async def add_user(interaction: discord.Interaction, user: discord.User):
    if not interaction.user.guild_permissions.manage_guild:
        return await interaction.response.send_message(
            "You need **Manage Server** to use this command.", ephemeral=True
        )

    staff = read_staff()
    if str(user.id) in map(str, staff):
        return await interaction.response.send_message(
            f"{user} is already ticket staff.", ephemeral=True
        )

    staff.append(str(user.id))
    write_staff(staff)
    await interaction.response.send_message(
        f"Added {user} to ticket staff.", ephemeral=True
    )


# ---------- PREFIX COMMAND !post-ticket ----------
@bot.command(name="post-ticket")
@commands.has_permissions(manage_guild=True)
async def post_ticket(ctx: commands.Context, channel_id: int, *, ticket_category: str):
    channel = ctx.guild.get_channel(channel_id)
    if channel is None:
        channel = bot.get_channel(channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(channel_id)
        except Exception:
            return await ctx.reply("Channel not found.")

    embed = discord.Embed(
        title="BSN Support Tickets",
        description="Click a button below to open a ticket. Please only open one ticket per issue.",
        colour=discord.Colour.from_str("#ffcc00"),
    )

    view = TicketPanelView(ticket_category)
    await channel.send(embed=embed, view=view)
    await ctx.reply(f"Ticket panel sent in {channel.mention}.")


@post_ticket.error
async def post_ticket_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.reply("You need **Manage Server** to use this command.")
    else:
        raise error


bot.run(os.getenv("TOKEN"))
