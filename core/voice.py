import subprocess
import re

from core.assistant import chat, NAME


def clean_for_speech(text):
    """Remove common Markdown formatting before speaking."""

    text = re.sub(r"```.*?```", " Code block omitted. ", text, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"!\[.*?\]\(.*?\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.M)
    text = re.sub(r"^\s*\d+\.\s+", "", text, flags=re.M)
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"\*(.*?)\*", r"\1", text)
    text = re.sub(r"__(.*?)__", r"\1", text)
    text = re.sub(r"_(.*?)_", r"\1", text)

    # Avoid reading Markdown table separators aloud.
    text = re.sub(r"^\s*\|?[\s:|-]+\|?\s*$", "", text, flags=re.M)
    text = text.replace("|", ". ")

    return re.sub(r"\s+", " ", text).strip()


def speak(text):
    spoken_text = clean_for_speech(text)

    print(f"\n{NAME}: {text}\n")

    if not spoken_text:
        return

    try:
        subprocess.run(
            ["termux-tts-speak", "-r", "1.2", "-p", "1.08", spoken_text],
            check=True,
            timeout=120
        )
    except Exception as error:
        print("Voice error:", error)


def listen():
    print(f"\n🎙️ {NAME} is listening...")

    try:
        result = subprocess.run(
            ["termux-speech-to-text", "-p"],
            capture_output=True,
            text=True,
            timeout=90
        )

        lines = [
            line.strip()
            for line in result.stdout.splitlines()
            if line.strip()
        ]

        return lines[-1] if lines else ""

    except subprocess.TimeoutExpired:
        print("Listening timed out.")
        return ""

    except Exception as error:
        print("Microphone error:", error)
        return ""


def main():
    print("\n================================")
    print(f"       {NAME} VOICE ASSISTANT")
    print("================================\n")

    speak(f"Hello! I'm {NAME}. Your voice assistant is ready.")

    while True:
        question = listen()

        if not question:
            print(f"{NAME}: I didn't catch that.")
            continue

        print("You:", question)

        if question.lower().strip() in [
            "exit", "quit", "stop ash",
            "goodbye ash", "shutdown"
        ]:
            speak("Okay! Take care. See you soon!")
            break

        answer = chat(question, input_mode="voice")
        speak(answer)


if __name__ == "__main__":
    main()
