import pytest

from voice_keyboard.cleanup.rules import clean

CASES = [
    # --- pure fillers ---
    ("Um, I think we should go.", "I think we should go."),
    ("I think, uh, we should go.", "I think we should go."),
    ("So, um, what do you think?", "So what do you think?"),
    ("Umm I don't know.", "I don't know."),
    ("Uh, hello there.", "Hello there."),
    ("It was, er, about five o'clock.", "It was about five o'clock."),
    ("Erm, can you hear me?", "Can you hear me?"),
    ("Hmm, let me check.", "Let me check."),
    ("We need, uh, um, more time.", "We need more time."),
    ("That's it, um.", "That's it."),
    ("Mm, sounds good.", "Sounds good."),
    ("Ah, I see what you mean.", "I see what you mean."),
    ("The, uh, server is down.", "The server is down."),
    ("Send it to, um, Sarah.", "Send it to Sarah."),
    ("uh-huh, that works.", "That works."),
    ("Uh-huh.", "Uh-huh."),
    ("Mhm.", ""),
    # --- discourse markers used as fillers ---
    ("Like, I don't even know.", "I don't even know."),
    ("It was, like, really good.", "It was really good."),
    ("You know, it's complicated.", "It's complicated."),
    ("It's, you know, complicated.", "It's complicated."),
    ("I mean, it works.", "It works."),
    ("It's fine, you know.", "It's fine."),
    ("It was, kind of, weird.", "It was weird."),
    ("We could, sort of, merge them.", "We could merge them."),
    ("That's how it is, right?", "That's how it is, right?"),
    # --- real words that must survive ---
    ("I like it.", "I like it."),
    ("You know the answer.", "You know the answer."),
    ("It looks like a bug.", "It looks like a bug."),
    ("Like I said, it's broken.", "Like I said, it's broken."),
    ("I mean what I say.", "I mean what I say."),
    ("Do you know what time it is?", "Do you know what time it is?"),
    ("It's kind of you to help.", "It's kind of you to help."),
    ("What sort of file is this?", "What sort of file is this?"),
    ("The umbrella is wet.", "The umbrella is wet."),
    ("Ahmed sent the error log.", "Ahmed sent the error log."),
    ("Hmmm is not a word.", "Is not a word."),
    ("Run the her command.", "Run the her command."),
    # --- stutters ---
    ("I I I think so.", "I think so."),
    ("th- the build failed.", "The build failed."),
    ("W-what happened?", "What happened?"),
    ("The the server crashed.", "The server crashed."),
    ("We we need to talk.", "We need to talk."),
    ("Please re-read the email.", "Please re-read the email."),
    ("Check the e-mail.", "Check the e-mail."),
    # --- repeated phrases ---
    ("We should we should go.", "We should go."),
    ("I think, I think we're done.", "I think we're done."),
    ("Can you can you hear me?", "Can you hear me?"),
    ("Open the file open the file now.", "Open the file now."),
    ("It is in the in the folder.", "It is in the folder."),
    ("Let me see let me see let me see.", "Let me see."),
    # --- emphasis and grammatical doubles kept ---
    ("It's very very important.", "It's very very important."),
    ("No no no, don't do that.", "No no no, don't do that."),
    ("Bye bye.", "Bye bye."),
    ("It was so so.", "It was so so."),
    ("I know that that is true.", "I know that that is true."),
    ("She had had enough.", "She had had enough."),
    ("What it is is a bug.", "What it is is a bug."),
    ("Port 80 80 is open.", "Port 80 80 is open."),
    # --- tidy-up ---
    ("  hello   world  ", "Hello world"),
    ("hello , world .", "Hello, world."),
    ("first. second sentence.", "First. Second sentence."),
    ("Use it, e.g. for tests.", "Use it, e.g. for tests."),
    ("Um.", ""),
    ("", ""),
    ("Hyprland and CachyOS work.", "Hyprland and CachyOS work."),
    ("Wait... um... okay.", "Wait... okay."),
]


@pytest.mark.parametrize("raw,expected", CASES)
def test_clean(raw, expected):
    assert clean(raw) == expected


def test_case_count():
    assert len(CASES) >= 50


def test_custom_keep_repeats():
    assert clean("go go go", keep_repeats=["go"]) == "Go go go"
    assert clean("very very good", keep_repeats=[]) == "Very good"
