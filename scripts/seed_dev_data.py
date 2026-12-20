import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Final

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pwdlib import PasswordHash  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.models.group import Group, GroupMembership, GroupMovie  # noqa: E402
from app.models.movie import Movie  # noqa: E402
from app.models.personal import PersonalEntry  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services.group_status import recompute_watched_statuses_sync  # noqa: E402

PASSWORD = "correct horse"
GROUP_NAME = "Friday Film Club"
USER_EMAILS = {
    "alice": "alice@example.com",
    "bob": "bob@example.com",
    "carol": "carol@example.com",
}
USERNAMES = tuple(USER_EMAILS)
SCORES = {
    27205: {"alice": 8.5, "bob": 7.0, "carol": 9.0},
    155: {"alice": 8.0},
}


@dataclass(frozen=True)
class MovieFixture:
    tmdb_id: int
    title: str
    release_date: date
    runtime: int
    genres: str
    director: str
    writers: str
    actors: str
    poster_path: str
    backdrop_path: str
    tmdb_score: float
    vote_count: int
    description: str


MOVIE_FIXTURES: Final[tuple[MovieFixture, ...]] = (
    MovieFixture(
        tmdb_id=27205,
        title="Inception",
        release_date=date(2010, 7, 15),
        runtime=148,
        genres="Action, Science Fiction, Adventure",
        director="Christopher Nolan",
        writers="Christopher Nolan",
        actors="Leonardo DiCaprio, Joseph Gordon-Levitt, Elliot Page",
        poster_path="https://image.tmdb.org/t/p/w500/oYuLEt3zVCKq57qu2F8dT7NIa6f.jpg",
        backdrop_path="https://image.tmdb.org/t/p/original/8ZTVqvKDQ8emSGUEMjsS4yHAwrp.jpg",
        tmdb_score=8.364,
        vote_count=34495,
        description=(
            "Cobb, a skilled thief who commits corporate espionage by infiltrating the subconscious of his targets "
            'is offered a chance to regain his old life as payment for a task considered to be impossible: "inception", '
            "the implantation of another person's idea into a target's subconscious."
        ),
    ),
    MovieFixture(
        tmdb_id=155,
        title="The Dark Knight",
        release_date=date(2008, 7, 16),
        runtime=152,
        genres="Drama, Action, Crime, Thriller",
        director="Christopher Nolan",
        writers="Jonathan Nolan, Christopher Nolan",
        actors="Christian Bale, Heath Ledger, Aaron Eckhart",
        poster_path="https://image.tmdb.org/t/p/w500/qJ2tW6WMUDux911r6m7haRef0WH.jpg",
        backdrop_path="https://image.tmdb.org/t/p/original/nMKdUUepR0i5zn0y1T4CsSB5chy.jpg",
        tmdb_score=8.512,
        vote_count=30619,
        description=(
            "Batman raises the stakes in his war on crime. With the help of Lt. Jim Gordon and District Attorney "
            "Harvey Dent, Batman sets out to dismantle the remaining criminal organizations that plague the streets. "
            "The partnership proves to be effective, but they soon find themselves prey to a reign of chaos unleashed "
            "by a rising criminal mastermind known to the terrified citizens of Gotham as the Joker."
        ),
    ),
    MovieFixture(
        tmdb_id=157336,
        title="Interstellar",
        release_date=date(2014, 11, 5),
        runtime=169,
        genres="Adventure, Drama, Science Fiction",
        director="Christopher Nolan",
        writers="Jonathan Nolan, Christopher Nolan",
        actors="Matthew McConaughey, Anne Hathaway, Jessica Chastain",
        poster_path="https://image.tmdb.org/t/p/w500/gEU2QniE6E77NI6lCU6MxlNBvIx.jpg",
        backdrop_path="https://image.tmdb.org/t/p/original/pbrkL804c8yAv3zBZR4QPEafpAR.jpg",
        tmdb_score=8.417,
        vote_count=32571,
        description=(
            "The adventures of a group of explorers who make use of a newly discovered wormhole to surpass the "
            "limitations on human space travel and conquer the vast distances involved in an interstellar voyage."
        ),
    ),
    MovieFixture(
        tmdb_id=120467,
        title="The Grand Budapest Hotel",
        release_date=date(2014, 2, 8),
        runtime=100,
        genres="Comedy, Drama",
        director="Wes Anderson",
        writers="Wes Anderson, Hugo Guinness",
        actors="Ralph Fiennes, F. Murray Abraham, Tony Revolori, Adrien Brody, Willem Dafoe",
        poster_path="https://image.tmdb.org/t/p/w500/eWdyYQreja6JGCzqHWXpWHDrrPo.jpg",
        backdrop_path="https://image.tmdb.org/t/p/original/xHDynIimfsgj0ZOs0j5ma8v1vmM.jpg",
        tmdb_score=8.026,
        vote_count=16919,
        description=(
            "A legendary concierge at a famous European hotel between the wars strikes up a friendship with a young "
            "employee who becomes his trusted protege, amid a stolen painting and a battle for a family fortune."
        ),
    ),
    MovieFixture(
        tmdb_id=346648,
        title="Paddington 2",
        release_date=date(2017, 11, 5),
        runtime=104,
        genres="Adventure, Comedy, Family",
        director="Paul King",
        writers="Paul King, Simon Farnaby, Jon Croker, Mark Burton",
        actors="Ben Whishaw, Sally Hawkins, Hugh Bonneville, Madeleine Harris, Samuel Joslin",
        poster_path="https://image.tmdb.org/t/p/w500/1OJ9vkD5xPt3skC6KguyXAgagRZ.jpg",
        backdrop_path="https://image.tmdb.org/t/p/original/iJgNOTSBNrC90U2xyYq9ln0b35o.jpg",
        tmdb_score=7.495,
        vote_count=3035,
        description=(
            "Paddington, happily settled with the Browns, picks up a series of odd jobs to buy the perfect present "
            "for his Aunt Lucy, but the gift is stolen."
        ),
    ),
    MovieFixture(
        tmdb_id=545611,
        title="Everything Everywhere All at Once",
        release_date=date(2022, 3, 24),
        runtime=140,
        genres="Action, Adventure, Science Fiction",
        director="Daniel Kwan, Daniel Scheinert",
        writers="Daniel Kwan, Daniel Scheinert",
        actors="Michelle Yeoh, Stephanie Hsu, Ke Huy Quan, James Hong, Jamie Lee Curtis",
        poster_path="https://image.tmdb.org/t/p/w500/u68AjlvlutfEIcpmbYpKcdi09ut.jpg",
        backdrop_path="https://image.tmdb.org/t/p/original/fIwiFha3WPu5nHkBeMQ4GzEk0Hv.jpg",
        tmdb_score=7.712,
        vote_count=8849,
        description=(
            "An aging Chinese immigrant is swept up in an insane adventure in which she alone can save what matters "
            "to her by connecting with the lives she could have led in other universes."
        ),
    ),
    MovieFixture(
        tmdb_id=346698,
        title="Barbie",
        release_date=date(2023, 7, 19),
        runtime=114,
        genres="Comedy, Adventure, Fantasy",
        director="Greta Gerwig",
        writers="Noah Baumbach, Greta Gerwig",
        actors="Margot Robbie, Ryan Gosling, America Ferrera, Ariana Greenblatt, Issa Rae",
        poster_path="https://image.tmdb.org/t/p/w500/iuFNMS8U5cb6xfzi51Dbkovj7vM.jpg",
        backdrop_path="https://image.tmdb.org/t/p/original/1esAE8sLJRWWFsLLeh5r3g2WanI.jpg",
        tmdb_score=6.899,
        vote_count=12007,
        description=(
            "Barbie and Ken are having the time of their lives in the colorful world of Barbie Land until a trip to "
            "the real world reveals the joys and perils of living among humans."
        ),
    ),
    MovieFixture(
        tmdb_id=872585,
        title="Oppenheimer",
        release_date=date(2023, 7, 19),
        runtime=181,
        genres="Drama, History, War",
        director="Christopher Nolan",
        writers="Christopher Nolan, Martin J. Sherwin, Kai Bird",
        actors="Cillian Murphy, Emily Blunt, Matt Damon, Robert Downey Jr., Florence Pugh",
        poster_path="https://image.tmdb.org/t/p/w500/8Gxv8gSFCU0XGDykEGv7zR1n2ua.jpg",
        backdrop_path="https://image.tmdb.org/t/p/original/neeNHeXjMF5fXoCJRsOmkNGC7q.jpg",
        tmdb_score=8.023,
        vote_count=13195,
        description=(
            "The story of J. Robert Oppenheimer's role in the development of the atomic bomb during World War II."
        ),
    ),
    MovieFixture(
        tmdb_id=569094,
        title="Spider-Man: Across the Spider-Verse",
        release_date=date(2023, 5, 31),
        runtime=140,
        genres="Animation, Action, Adventure, Science Fiction",
        director="Joaquim Dos Santos, Kemp Powers, Justin K. Thompson",
        writers="Phil Lord, Christopher Miller, David Callaham",
        actors="Shameik Moore, Hailee Steinfeld, Oscar Isaac, Brian Tyree Henry, Luna Lauren Velez",
        poster_path="https://image.tmdb.org/t/p/w500/8Vt6mWEReuy4Of61Lnj5Xj704m8.jpg",
        backdrop_path="https://image.tmdb.org/t/p/original/kVd3a9YeLGkoeR50jGEXM6EqseS.jpg",
        tmdb_score=8.343,
        vote_count=9725,
        description=(
            "After reuniting with Gwen Stacy, Miles Morales is catapulted across the Multiverse where he encounters a "
            "team of Spider-People and must decide how to handle a new threat."
        ),
    ),
    MovieFixture(
        tmdb_id=666277,
        title="Past Lives",
        release_date=date(2023, 6, 2),
        runtime=106,
        genres="Drama, Romance",
        director="Celine Song",
        writers="Celine Song",
        actors="Greta Lee, Teo Yoo, John Magaro, Moon Seung-ah, Leem Seung-min",
        poster_path="https://image.tmdb.org/t/p/w500/k3waqVXSnvCZWfJYNtdamTgTtTA.jpg",
        backdrop_path="https://image.tmdb.org/t/p/original/7HR38hMBl23lf38MAN63y4pKsHz.jpg",
        tmdb_score=7.7,
        vote_count=2634,
        description=(
            "After decades apart, childhood friends Nora and Hae Sung reunite in New York for one fateful weekend "
            "as they confront notions of destiny, love, and the choices that make a life."
        ),
    ),
)


def _get_or_create_user(session: Session, username: str, email: str, password_hash: PasswordHash) -> User:
    user = session.scalar(select(User).where(User.username == username))
    if user is not None:
        if user.email is None:
            user.email = email
            user.email_verified_at = datetime.now(UTC)
        return user
    user = User(
        username=username,
        email=email,
        email_verified_at=datetime.now(UTC),
        password_hash=password_hash.hash(PASSWORD),
    )
    session.add(user)
    session.flush()
    return user


def _get_or_create_movie(session: Session, fixture: MovieFixture) -> Movie:
    movie = session.scalar(
        select(Movie).where(
            Movie.tmdb_id == fixture.tmdb_id,
            Movie.media_type == "movie",
        )
    )
    if movie is not None:
        if not movie.director:
            movie.director = fixture.director
        if not movie.writers:
            movie.writers = fixture.writers
        if not movie.actors:
            movie.actors = fixture.actors
        return movie
    movie = Movie(
        tmdb_id=fixture.tmdb_id,
        title=fixture.title,
        original_title=fixture.title,
        media_type="movie",
        description=fixture.description,
        status="Released",
        runtime=fixture.runtime,
        release_date=fixture.release_date,
        genres=fixture.genres,
        director=fixture.director,
        writers=fixture.writers,
        actors=fixture.actors,
        original_language="en",
        poster_path=fixture.poster_path,
        backdrop_path=fixture.backdrop_path,
        tmdb_score=fixture.tmdb_score,
        vote_count=fixture.vote_count,
    )
    session.add(movie)
    session.flush()
    return movie


def _get_or_create_group(session: Session) -> Group:
    group = session.scalar(select(Group).where(Group.name == GROUP_NAME))
    if group is not None:
        return group
    group = Group(name=GROUP_NAME, description="A weekly film club.")
    session.add(group)
    session.flush()
    return group


def _ensure_membership(session: Session, group: Group, user: User) -> None:
    membership = session.scalar(
        select(GroupMembership).where(
            GroupMembership.group_id == group.id,
            GroupMembership.user_id == user.id,
        )
    )
    if membership is None:
        session.add(GroupMembership(group_id=group.id, user_id=user.id))


def _get_or_create_group_movie(session: Session, group: Group, movie: Movie, suggested_by: User) -> GroupMovie:
    group_movie = session.scalar(
        select(GroupMovie).where(
            GroupMovie.group_id == group.id,
            GroupMovie.movie_id == movie.id,
        )
    )
    if group_movie is not None:
        return group_movie
    group_movie = GroupMovie(
        group_id=group.id,
        movie_id=movie.id,
        suggested_by_id=suggested_by.id,
    )
    session.add(group_movie)
    session.flush()
    return group_movie


def _upsert_personal_score(session: Session, movie: Movie, user: User, score: float) -> None:
    entry = session.scalar(
        select(PersonalEntry).where(
            PersonalEntry.user_id == user.id,
            PersonalEntry.movie_id == movie.id,
        )
    )
    value = Decimal(str(score))
    if entry is None:
        session.add(
            PersonalEntry(
                user_id=user.id,
                movie_id=movie.id,
                status="watched",
                score=value,
            )
        )
    else:
        entry.status = "watched"
        entry.score = value


def _refresh_statuses(session: Session, group: Group) -> None:
    recompute_watched_statuses_sync(session, group.id)


def seed(session: Session, *, quiet: bool = False) -> None:
    password_hash = PasswordHash.recommended()
    users = [_get_or_create_user(session, username, USER_EMAILS[username], password_hash) for username in USERNAMES]
    group = _get_or_create_group(session)
    _ensure_membership(session, group, users[0])
    for user in users[1:]:
        _ensure_membership(session, group, user)

    movies = [_get_or_create_movie(session, fixture) for fixture in MOVIE_FIXTURES]

    for movie in movies:
        _get_or_create_group_movie(session, group, movie, users[0])
        for username, score in SCORES.get(movie.tmdb_id or 0, {}).items():
            user = next(candidate for candidate in users if candidate.username == username)
            _upsert_personal_score(session, movie, user, score)

    session.flush()
    _refresh_statuses(session, group)
    session.commit()

    if quiet:
        return
    print(f"seed: users={', '.join(USERNAMES)} password={PASSWORD!r}")
    print(f"seed: group={group.name} id={group.id}")
    for movie in movies:
        print(f"seed: film tmdb_id={movie.tmdb_id} title={movie.title}")


def main() -> None:
    settings = Settings()
    engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True)

    with Session(engine) as session:
        seed(session)


if __name__ == "__main__":
    main()
