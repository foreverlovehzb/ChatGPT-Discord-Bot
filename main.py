
import os

from dotenv import load_dotenv
import discord

from src.discordBot import DiscordClient, Sender
from src.logger import logger
from src.chatgpt import ChatGPT, DALLE
from src.models import OpenAIModel
from src.memory import Memory
from src.server import keep_alive
from src.repo_clone_skill import RepoCloneSkill, RepoCloneError

load_dotenv()

models = OpenAIModel(api_key=os.getenv('OPENAI_API'), model_engine=os.getenv('OPENAI_MODEL_ENGINE'))

memory = Memory(system_message=os.getenv('SYSTEM_MESSAGE'))
chatgpt = ChatGPT(models, memory)
dalle = DALLE(models)
repo_clone_skill = RepoCloneSkill(default_workspace=os.getenv("REPO_CLONE_DEFAULT_DIR"))


def run():
    client = DiscordClient()
    sender = Sender()

    @client.tree.command(name="chat", description="Have a chat with ChatGPT")
    async def chat(interaction: discord.Interaction, *, message: str):
        user_id = interaction.user.id
        if interaction.user == client.user:
            return
        await interaction.response.defer()
        receive = chatgpt.get_response(user_id, message)
        await sender.send_message(interaction, message, receive)

    @client.tree.command(name="imagine", description="Generate image from text")
    async def imagine(interaction: discord.Interaction, *, prompt: str):
        if interaction.user == client.user:
            return
        await interaction.response.defer()
        image_url = dalle.generate(prompt)
        await sender.send_image(interaction, prompt, image_url)

    @client.tree.command(name="reset", description="Reset ChatGPT conversation history")
    async def reset(interaction: discord.Interaction):
        user_id = interaction.user.id
        logger.info(f"resetting memory from {user_id}")
        try:
            chatgpt.clean_history(user_id)
            await interaction.response.defer(ephemeral=True)
            await interaction.followup.send(f'> Reset ChatGPT conversation history < - <@{user_id}>')
        except Exception as e:
            logger.error(f"Error resetting memory: {e}")
            await interaction.followup.send('> Oops! Something went wrong. <')

    @client.tree.command(name="repo_login", description="Login to code system for clone skill")
    async def repo_login(
        interaction: discord.Interaction,
        server_url: str,
        auth_type: str,
        secret: str,
        username: str = ""
    ):
        await interaction.response.defer(ephemeral=True)
        user_id = str(interaction.user.id)
        try:
            message = repo_clone_skill.login(
                user_id=user_id,
                server_url=server_url,
                auth_type=auth_type,
                secret=secret,
                username=username or None
            )
            await interaction.followup.send(message, ephemeral=True)
        except RepoCloneError as e:
            await interaction.followup.send(f"登录失败：{e}", ephemeral=True)
        except Exception as e:
            logger.exception("repo_login error: %s", e)
            await interaction.followup.send("登录失败：系统异常。", ephemeral=True)

    @client.tree.command(name="repo_clone", description="Clone one repository to local path")
    async def repo_clone(
        interaction: discord.Interaction,
        repo_url: str,
        target_dir: str = ""
    ):
        await interaction.response.defer(ephemeral=True)
        user_id = str(interaction.user.id)
        try:
            message = repo_clone_skill.clone_repository(
                user_id=user_id,
                repo_http_url=repo_url,
                target_dir=target_dir or None
            )
            await interaction.followup.send(message, ephemeral=True)
        except RepoCloneError as e:
            await interaction.followup.send(f"克隆失败：{e}", ephemeral=True)
        except Exception as e:
            logger.exception("repo_clone error: %s", e)
            await interaction.followup.send("克隆失败：系统异常。", ephemeral=True)

    @client.tree.command(name="repo_clone_all", description="Clone all available repositories")
    async def repo_clone_all(
        interaction: discord.Interaction,
        target_dir: str = ""
    ):
        await interaction.response.defer(ephemeral=True)
        user_id = str(interaction.user.id)
        try:
            message = repo_clone_skill.clone_all_projects(
                user_id=user_id,
                target_dir=target_dir or None
            )
            await interaction.followup.send(message, ephemeral=True)
        except RepoCloneError as e:
            await interaction.followup.send(f"批量克隆失败：{e}", ephemeral=True)
        except Exception as e:
            logger.exception("repo_clone_all error: %s", e)
            await interaction.followup.send("批量克隆失败：系统异常。", ephemeral=True)

    @client.tree.command(name="repo_logout", description="Clear clone skill login session")
    async def repo_logout(interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        user_id = str(interaction.user.id)
        try:
            message = repo_clone_skill.logout(user_id=user_id)
            await interaction.followup.send(message, ephemeral=True)
        except Exception as e:
            logger.exception("repo_logout error: %s", e)
            await interaction.followup.send("退出失败：系统异常。", ephemeral=True)

    client.run(os.getenv('DISCORD_TOKEN'))


if __name__ == '__main__':
    keep_alive()
    run()
