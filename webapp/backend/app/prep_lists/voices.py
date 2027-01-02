"""How an NPC talks (#1858): a way of speaking, a habit and something they say.

The three are drawn apart, so no line may depend on another. No accents and no
spelling that imitates one: a way of speaking is something the GM can do.
"""

from app.prep_lists.people import lines

SPEECH = lines("""
quick, and drops the ends of words
answers a question with a question
slow, with a pause before every number
very quiet, so people lean in
loud, as if across a field
finishes other people’s sentences, often wrongly
speaks in lists: first, second, third
never says yes, only “I suppose”
repeats the last word you said
formal, even with children
starts in the middle of the story
whispers the names of important people
uses 1 long word in every sentence
laughs before the joke
speaks of {themself} by name
asks permission before bad news
talks to animals and people in the same voice
stops halfway and waits for you to guess
says everything twice, a little shorter the second time
flat, whatever the news
gives directions by what used to be there
counts reasons on {their} fingers
polite words, impatient voice
trails off and looks at the door
corrects small mistakes, kindly
speaks only when spoken to
begins every answer with “No,” even to agree
exact about times and distances
compares everything to fish
changes the subject when money comes up
talks faster when lying
calls everyone “friend”
calls nobody by name, and admits it
low and even, like somebody calming a horse
ends statements as if they were questions
quotes a grandmother
hums between sentences
tells you the price of everything
says the blunt thing, then apologizes
explains the same thing to each person in turn
""")

HABITS = lines("""
counts coins without looking at them
wipes the same spot on the table
looks at your boots first
turns a ring around and around
keeps 1 hand on the door
peels an apple in 1 long strip
writes things down, then crosses them out
stands so that nobody is behind {them}
offers food, and watches whether you eat it
taps twice on wood before answering
folds paper into small birds
checks the sky every few minutes
sharpens a knife that is already sharp
smells things before touching them
moves small objects into straight lines
won’t step on the threshold
pats each pocket in turn
chews a stalk of grass
ties and unties the same knot
stares at a point over your shoulder
draws in spilled flour or dust
straightens other people’s collars
picks up litter
never sits down
rubs an old injury when it is about to rain
puts salt on everything
closes 1 eye to think
carries a cup that is always empty
greets every cat
scratches marks on a tally stick
winds a watch that doesn’t run
leans on things that aren’t steady
cracks {their} knuckles, 1 by 1
covers {their} mouth to smile
hands you something to hold
keeps looking for a pair of glasses
walks while talking, and expects you to follow
breaks bread into equal pieces for everyone
looks up at every noise
throws a pinch of something over 1 shoulder
""")

SAYINGS = lines("""
That’ll cost you, friend.
I said what I saw.
Ask me again when it stops raining.
You didn’t hear it here.
It was fine yesterday.
I’ve buried better.
There’s a right way, and there’s what we did.
Mind the step.
That’s above my pay.
My mother would have thrown you out by now.
Everything floats, for a while.
I don’t do that anymore.
You have until the kettle boils.
Who told you that?
Nobody ever asks about the goats.
Let’s not use names.
It’s only stealing if they miss it.
I’ve had worse Tuesdays.
Put that down, please.
You’re the second lot this week.
If I were you, I’d eat first.
I know a shortcut. I don’t recommend it.
It’s not broken. It’s resting.
We close at sundown, and we mean it.
I never forget a hat.
Well, somebody has to.
Not in front of the horse.
I’ll deny it, of course.
That’s what the last one said.
Good. Bad, but good.
You’ll want a longer rope.
I was young, and it was dark.
Take it or leave it, but decide.
You get used to the smell.
Everyone comes back for something.
I only count what I can carry.
Tell them I was brave.
It’s a long story, and I come out of it badly.
Don’t thank me yet.
There were 3 of us, once.
""")
