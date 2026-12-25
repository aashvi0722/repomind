"""The web page. Start it with: streamlit run src/repomind/app.py"""

import streamlit as st

from repomind.chunking import Chunk
from repomind.config import Settings
from repomind.errors import RepoMindError
from repomind.service import RepoMind
from repomind.source import RepoId


def without_images(text: str) -> str:
    """Keep the browser from loading images that an answer mentions.

    Code in a repository could trick the AI into writing an image address that
    contains private data, which would be sent as soon as it is displayed.
    """
    return text.replace("![", "!\\[").replace("<", "&lt;")


def show_sources(sources: list[Chunk]) -> None:
    if not sources:
        return
    with st.expander(f"Code used for this answer ({len(sources)})"):
        for chunk in sources:
            st.text(f"{chunk.location}  {chunk.name}")
            st.code(chunk.code, language="python")


def choose_repo(mind: RepoMind) -> RepoId | None:
    with st.sidebar:
        st.header("Repositories")
        with st.form("add", clear_on_submit=True):
            link = st.text_input("GitHub link", placeholder="https://github.com/psf/requests")
            if st.form_submit_button("Add or update", type="primary"):
                try:
                    with st.spinner("Downloading and reading the code..."):
                        info = mind.add(RepoId.parse(link))
                    st.session_state["repo"] = str(info.repo)
                    st.success(f"Read {info.files} files.")
                except RepoMindError as error:
                    st.error(str(error))
        names = [str(info.repo) for info in mind.indexes.all()]
        if not names:
            return None
        return RepoId.parse(st.radio("Ask about", names, key="repo"))


def chat(mind: RepoMind, repo: RepoId) -> None:
    st.subheader(str(repo))
    history = st.session_state.setdefault(f"history:{repo}", [])
    for question, answer in history:
        st.chat_message("user").text(question)
        with st.chat_message("assistant"):
            st.markdown(without_images(answer.text))
            show_sources(answer.sources)

    question = st.chat_input("How does this project...")
    if not question:
        return
    st.chat_message("user").text(question)
    with st.chat_message("assistant"):
        try:
            with st.spinner("Reading the code. This can take a while on a small computer."):
                answer = mind.ask(repo, question)
        except RepoMindError as error:
            st.error(str(error))
            return
        st.markdown(without_images(answer.text))
        show_sources(answer.sources)
    history.append((question, answer))


def main() -> None:
    st.set_page_config(page_title="RepoMind", page_icon="🧠", layout="wide")
    st.title("🧠 RepoMind")
    st.caption("Ask questions about any GitHub repository, and see the code behind every answer.")
    try:
        mind = RepoMind(Settings.from_env())
    except RepoMindError as error:
        st.error(str(error))
        return
    repo = choose_repo(mind)
    if repo:
        chat(mind, repo)
    else:
        st.info("Add a GitHub repository on the left to get started.")


if __name__ == "__main__":
    main()
