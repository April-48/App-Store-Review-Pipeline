"""Exploratory analysis and report generation for collected reviews."""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

os.environ.setdefault("MPLCONFIGDIR", str(Path.cwd() / ".matplotlib"))
os.environ.setdefault("XDG_CACHE_HOME", str(Path.cwd() / ".cache"))
os.environ.setdefault("MPLBACKEND", "Agg")

import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns

try:
    from langdetect import DetectorFactory, LangDetectException, detect
except ModuleNotFoundError:
    DetectorFactory = None
    LangDetectException = Exception
    detect = None

from appstore_pipeline.models import AnalysisConfig, AnalysisResult
from appstore_pipeline.storage import (
    DELIVERY_REVIEW_COLUMNS,
    ensure_parent,
    read_jsonl,
    to_delivery_review_record,
)


if DetectorFactory is not None:
    DetectorFactory.seed = 42


MISSING_FIELD_COLUMNS = ["review_text", "title", "version", "review_date", "rating"]


def run_analysis(config: AnalysisConfig) -> AnalysisResult:
    df = prepare_dataframe(config.input_path, config.language_sample_size)
    save_outputs(df, config.processed_output_path, config.csv_output_path)
    figures = plot_outputs(df, config.figures_dir)
    write_summary_stats(df, config.summary_output_path)
    generate_report(df, config.report_output_path, figures)
    return AnalysisResult(
        row_count=len(df),
        processed_output_path=config.processed_output_path,
        csv_output_path=config.csv_output_path,
        report_output_path=config.report_output_path,
        figures_dir=config.figures_dir,
        summary_output_path=config.summary_output_path,
    )


def prepare_dataframe(input_path: str, language_sample_size: int) -> pd.DataFrame:
    df = load_reviews(input_path)
    if df.empty:
        raise ValueError(f"No rows found in {input_path}")

    df = standardize_delivery_schema(df)
    df["review_text"] = df["review_text"].fillna("").astype(str)
    df["title"] = df["title"].fillna("").astype(str)
    df["version"] = df["version"].fillna("").astype(str)
    df["rating"] = pd.to_numeric(df["rating"], errors="coerce")
    df["review_date"] = pd.to_datetime(df["review_date"], errors="coerce", utc=True)
    df["collected_at"] = pd.to_datetime(df["collected_at"], errors="coerce", utc=True)

    df["review_length_chars"] = df["review_text"].str.len()
    df["review_length_words"] = df["review_text"].apply(word_count)
    df["title_length_chars"] = df["title"].str.len()
    df["review_normalized"] = (
        df["review_text"]
        .str.lower()
        .str.replace(r"\s+", " ", regex=True)
        .str.strip()
    )

    lang_values = pd.Series(["not_sampled"] * len(df), index=df.index, dtype="object")
    sample_index = df.index[:language_sample_size]
    lang_values.loc[sample_index] = df.loc[sample_index, "review_text"].apply(
        detect_language_safe
    )
    df["language_detected"] = lang_values

    df["is_missing_review"] = df["review_text"].str.strip().eq("")
    df["contains_url"] = df["review_text"].str.contains(
        r"https?://|www\.",
        case=False,
        regex=True,
        na=False,
    )
    df["contains_html"] = df["review_text"].str.contains(r"<[^>]+>", regex=True, na=False)
    df["contains_newline"] = df["review_text"].str.contains(
        r"\n|\r",
        regex=True,
        na=False,
    )
    df["contains_emoji_or_symbol"] = df["review_text"].apply(contains_emoji_or_symbol)
    df["contains_mojibake"] = df["review_text"].apply(contains_mojibake)
    df["is_all_caps"] = df["review_text"].apply(is_all_caps)

    df["duplicate_review_id"] = False
    has_review_id = df["review_id"].notna() & df["review_id"].astype(str).str.strip().ne("")
    df.loc[has_review_id, "duplicate_review_id"] = df.loc[has_review_id].duplicated(
        subset=["review_id"],
        keep=False,
    )
    df["duplicate_content_key"] = df.duplicated(
        subset=["app_id", "review_normalized", "rating", "review_date"],
        keep=False,
    )
    df["duplicate_app_text"] = df.duplicated(
        subset=["app_id", "review_normalized"],
        keep=False,
    )
    df["duplicate_global_text"] = df.duplicated(
        subset=["review_normalized"],
        keep=False,
    )

    return df


def load_reviews(input_path: str) -> pd.DataFrame:
    path = Path(input_path)
    if not path.exists():
        raise FileNotFoundError(f"Input not found: {input_path}")
    if path.suffix.lower() == ".jsonl":
        records = [to_delivery_review_record(record) for record in read_jsonl(input_path)]
        return pd.DataFrame(records, columns=DELIVERY_REVIEW_COLUMNS)
    return pd.read_csv(path)


def standardize_delivery_schema(df: pd.DataFrame) -> pd.DataFrame:
    normalized = df.copy()
    if "category" not in normalized.columns:
        if "target_category" in normalized.columns:
            normalized["category"] = normalized["target_category"]
        elif "primary_genre" in normalized.columns:
            normalized["category"] = normalized["primary_genre"]
    if "review_text" not in normalized.columns and "review" in normalized.columns:
        normalized["review_text"] = normalized["review"]
    if "version" not in normalized.columns and "app_version" in normalized.columns:
        normalized["version"] = normalized["app_version"]
    if "source" not in normalized.columns:
        normalized["source"] = "apple_app_store"

    for column in DELIVERY_REVIEW_COLUMNS:
        if column not in normalized.columns:
            normalized[column] = pd.NA
    return normalized[DELIVERY_REVIEW_COLUMNS].copy()


def detect_language_safe(text: Any) -> str | None:
    if not isinstance(text, str) or not text.strip():
        return None
    if detect is None:
        return "langdetect_missing"
    compact = text.strip()
    if len(compact) < 3:
        return "too_short"
    try:
        return detect(compact)
    except LangDetectException:
        return "unknown"


def word_count(text: Any) -> int:
    if not isinstance(text, str):
        return 0
    return len(re.findall(r"\b\w+\b", text))


def contains_emoji_or_symbol(text: Any) -> bool:
    if not isinstance(text, str):
        return False
    return any(ord(ch) > 10000 for ch in text)


def contains_mojibake(text: Any) -> bool:
    if not isinstance(text, str):
        return False
    return bool(re.search(r"\uFFFD|Ã|Â|â[^\s]", text))


def is_all_caps(text: Any) -> bool:
    if not isinstance(text, str):
        return False
    letters = re.findall(r"[A-Za-z]", text)
    if len(letters) < 5:
        return False
    upper = sum(1 for ch in letters if ch.isupper())
    return upper / len(letters) >= 0.8


def save_outputs(df: pd.DataFrame, processed_out: str, csv_out: str) -> None:
    ensure_parent(processed_out)
    ensure_parent(csv_out)
    out_df = df.drop(columns=["review_normalized"])
    out_df.to_parquet(processed_out, index=False)
    out_df.to_csv(csv_out, index=False)


def plot_outputs(df: pd.DataFrame, figures_dir: str) -> dict[str, str]:
    out_dir = Path(figures_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sns.set_theme(style="whitegrid")
    figures: dict[str, str] = {}

    rating_counts = (
        df["rating"].dropna().astype("int64").value_counts().reindex([1, 2, 3, 4, 5], fill_value=0)
    )
    plt.figure(figsize=(8, 5))
    sns.barplot(x=rating_counts.index.astype(str), y=rating_counts.values, color="#4C78A8")
    plt.title("Rating Distribution")
    plt.xlabel("Rating")
    plt.ylabel("Review Count")
    figures["rating_distribution"] = save_figure(out_dir / "rating_distribution.png")

    plt.figure(figsize=(8, 5))
    capped_lengths = df["review_length_words"].clip(
        upper=max(df["review_length_words"].quantile(0.99), 1)
    )
    sns.histplot(capped_lengths, bins=40, color="#F58518")
    plt.title("Review Length Distribution")
    plt.xlabel("Words, capped at p99")
    plt.ylabel("Review Count")
    figures["review_length_distribution"] = save_figure(
        out_dir / "review_length_distribution.png"
    )

    dated = df.dropna(subset=["review_date"]).copy()
    if not dated.empty:
        monthly = dated.set_index("review_date").resample("ME").size().tail(36)
        plt.figure(figsize=(10, 5))
        if len(monthly) > 1:
            monthly.plot(kind="line", marker="o", color="#54A24B")
        else:
            monthly.plot(kind="bar", color="#54A24B")
        plt.title("Reviews Over Time")
        plt.xlabel("Month")
        plt.ylabel("Review Count")
        figures["reviews_over_time"] = save_figure(out_dir / "reviews_over_time.png")

    plt.figure(figsize=(10, 7))
    app_counts = df["app_name"].fillna("Unknown").value_counts().head(25)
    sns.barplot(x=app_counts.values, y=app_counts.index, color="#E45756")
    plt.title("App Coverage")
    plt.xlabel("Review Count")
    plt.ylabel("App")
    figures["app_coverage"] = save_figure(out_dir / "app_coverage.png")

    plt.figure(figsize=(10, 6))
    category_counts = df["category"].fillna("Unknown").value_counts().head(20)
    sns.barplot(x=category_counts.values, y=category_counts.index, color="#B279A2")
    plt.title("Category Coverage")
    plt.xlabel("Review Count")
    plt.ylabel("Category")
    figures["category_coverage"] = save_figure(out_dir / "category_coverage.png")

    missing_counts = pd.Series(
        {field: missing_count(df, field) for field in MISSING_FIELD_COLUMNS}
    )
    plt.figure(figsize=(8, 5))
    sns.barplot(x=missing_counts.values, y=missing_counts.index, color="#72B7B2")
    plt.title("Missing Fields")
    plt.xlabel("Missing or Blank Count")
    plt.ylabel("Field")
    figures["missing_fields"] = save_figure(out_dir / "missing_fields.png")

    duplicate_counts = pd.Series(
        {
            "review_id": int(df["duplicate_review_id"].sum()),
            "app_text_rating_date": int(df["duplicate_content_key"].sum()),
            "app_text_only": int(df["duplicate_app_text"].sum()),
            "global_text_only": int(df["duplicate_global_text"].sum()),
        }
    )
    plt.figure(figsize=(8, 5))
    sns.barplot(x=duplicate_counts.values, y=duplicate_counts.index, color="#9D755D")
    plt.title("Duplicate Summary")
    plt.xlabel("Rows Flagged")
    plt.ylabel("Duplicate Check")
    figures["duplicate_summary"] = save_figure(out_dir / "duplicate_summary.png")

    lang_counts = df["language_detected"].fillna("unknown").value_counts().head(12)
    plt.figure(figsize=(8, 5))
    sns.barplot(x=lang_counts.values, y=lang_counts.index, color="#59A14F")
    plt.title("Language Distribution")
    plt.xlabel("Review Count")
    plt.ylabel("Detected Language")
    figures["language_distribution"] = save_figure(out_dir / "language_distribution.png")

    return figures


def save_figure(path: Path) -> str:
    plt.tight_layout()
    plt.savefig(path, dpi=160)
    plt.close()
    return str(path)


def write_summary_stats(df: pd.DataFrame, summary_out: str) -> None:
    ensure_parent(summary_out)
    total = len(df)
    sampled = df["language_detected"].ne("not_sampled")
    non_english = sampled & ~df["language_detected"].isin(
        ["en", "too_short", "unknown", "langdetect_missing", None]
    )
    stats = {
        "total_reviews": total,
        "number_of_apps": df["app_id"].nunique(dropna=True),
        "number_of_categories": df["category"].nunique(dropna=True),
        "oldest_review_date": format_timestamp(df["review_date"].min()),
        "latest_review_date": format_timestamp(df["review_date"].max()),
        "average_rating": round(float(df["rating"].mean()), 4),
        "average_review_length_chars": round(float(df["review_length_chars"].mean()), 4),
        "average_review_length_words": round(float(df["review_length_words"].mean()), 4),
        "median_review_length_words": round(float(df["review_length_words"].median()), 4),
        "short_review_count_le_3_words": int((df["review_length_words"] <= 3).sum()),
        "short_review_rate_le_3_words": rate((df["review_length_words"] <= 3).sum(), total),
        "duplicate_review_id_count": int(df["duplicate_review_id"].sum()),
        "duplicate_content_key_count": int(df["duplicate_content_key"].sum()),
        "duplicate_review_id_rate": rate(df["duplicate_review_id"].sum(), total),
        "missing_field_rate_mean": round(
            sum(missing_count(df, col) for col in MISSING_FIELD_COLUMNS)
            / (total * len(MISSING_FIELD_COLUMNS)),
            6,
        )
        if total
        else 0,
        "five_star_rate": rate((df["rating"] == 5).sum(), total),
        "one_two_star_rate": rate(df["rating"].isin([1, 2]).sum(), total),
        "non_english_sample_rate": rate(non_english.sum(), sampled.sum()),
    }
    pd.DataFrame([{"metric": key, "value": value} for key, value in stats.items()]).to_csv(
        summary_out,
        index=False,
    )


def generate_report(df: pd.DataFrame, report_out: str, figures: dict[str, str]) -> None:
    ensure_parent(report_out)

    total = len(df)
    app_count = df["app_id"].nunique(dropna=True)
    category_count = df["category"].nunique(dropna=True)
    min_date = df["review_date"].min()
    max_date = df["review_date"].max()
    rating_counts = (
        df["rating"].dropna().astype("int64").value_counts().reindex([1, 2, 3, 4, 5], fill_value=0)
    )
    category_counts = df["category"].fillna("Unknown").value_counts()
    app_counts = df["app_name"].fillna("Unknown").value_counts()
    lang_counts = df["language_detected"].fillna("unknown").value_counts()
    missing_counts = pd.Series(
        {field: missing_count(df, field) for field in MISSING_FIELD_COLUMNS}
    )

    short_reviews = int((df["review_length_words"] <= 3).sum())
    low_info_phrases = {"good", "nice", "love it"}
    low_info_count = int(df["review_normalized"].isin(low_info_phrases).sum())
    duplicate_id = int(df["duplicate_review_id"].sum())
    duplicate_content = int(df["duplicate_content_key"].sum())
    duplicate_text = int(df["duplicate_global_text"].sum())
    sampled = df["language_detected"].ne("not_sampled")
    non_english = sampled & ~df["language_detected"].isin(
        ["en", "too_short", "unknown", "langdetect_missing", None]
    )

    five_star_count = int((df["rating"] == 5).sum())
    low_rating_count = int(df["rating"].isin([1, 2]).sum())
    rating_fit = (
        "Yes. The dataset contains enough low-rating and high-rating reviews to support sentiment/topic analysis."
        if rate_number(low_rating_count, total) >= 0.15 and rating_counts.gt(0).sum() >= 4
        else "Partially. It can support descriptive EDA, but rating imbalance should be handled before modeling."
    )
    volume_ok = total >= 10000
    coverage_ok = app_count >= 10 and category_count >= 5
    quality_ok = (
        rate_number(missing_counts.get("review_text", 0), total) < 0.01
        and rate_number(duplicate_content, total) < 0.05
    )
    suitability = (
        "Yes. Based on the EDA, this dataset is strong enough for the next MVP pipeline stage."
        if volume_ok and coverage_ok and quality_ok
        else "Directionally yes, but the current snapshot should be expanded or rebalanced before heavier downstream modeling."
    )

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines = [
        "# Apple App Store Reviews EDA",
        "",
        f"Generated at: {generated_at}",
        "",
        "## 1. Objective",
        "",
        "Build a reproducible collect -> clean -> analyze pipeline to decide whether Apple App Store reviews are usable for downstream analysis.",
        "",
        "## 2. Data Collection Method",
        "",
        "- App seeds are stored in `config/apps.yaml` with app name, App Store ID, category, and country.",
        "- The collector resolves app metadata through Apple's public iTunes endpoints and pulls recent customer review RSS pages.",
        "- Each record includes `collected_at` so repeated runs can support incremental ingestion and freshness checks.",
        "- Raw delivery CSV: `data/raw/apple_reviews_raw.csv`.",
        "- Cleaned dataset: `data/processed/apple_reviews_clean.csv`.",
        "",
        "## 3. Dataset Overview",
        "",
        f"- Total reviews: {total:,}",
        f"- Number of apps: {app_count:,}",
        f"- Number of categories: {category_count:,}",
        f"- Date range: {format_timestamp(min_date)} to {format_timestamp(max_date)}",
        f"- Average rating: {df['rating'].mean():.2f}",
        f"- Average review length: {df['review_length_words'].mean():.1f} words / {df['review_length_chars'].mean():.1f} chars",
        f"- Duplicate content-key rate: {pct(duplicate_content, total)}",
        f"- Mean missing rate for key fields: {sum(missing_counts) / (total * len(missing_counts)):.2%}",
        "",
        "## 4. Exploratory Analysis",
        "",
        "### A. Overall Dataset Summary",
        "",
        "The dataset covers multiple consumer app categories and includes the core fields needed for rating, text, freshness, and data-quality analysis.",
        "",
        "### B. Rating Distribution",
        "",
        markdown_table(rating_counts),
        "",
        f"- Five-star reviews: {five_star_count:,} ({pct(five_star_count, total)}).",
        f"- One- and two-star reviews: {low_rating_count:,} ({pct(low_rating_count, total)}).",
        f"- Rating suitability: {rating_fit}",
        "",
        f"![Rating distribution]({report_relative_path(report_out, figures.get('rating_distribution', ''))})",
        "",
        "### C. Review Length",
        "",
        f"- Average word count: {df['review_length_words'].mean():.1f}.",
        f"- Median word count: {df['review_length_words'].median():.1f}.",
        f"- Short reviews, <= 3 words: {short_reviews:,} ({pct(short_reviews, total)}).",
        f"- Exact low-information phrases (`good`, `nice`, `love it`): {low_info_count:,} ({pct(low_info_count, total)}).",
        "",
        f"![Review length distribution]({report_relative_path(report_out, figures.get('review_length_distribution', ''))})",
        "",
        "### D. Timestamp Distribution",
        "",
        f"- Oldest review date: {format_timestamp(min_date)}.",
        f"- Latest review date: {format_timestamp(max_date)}.",
        "- The public review feed is recent-first, making it suitable for recurring ingestion and freshness monitoring.",
        "",
        f"![Reviews over time]({report_relative_path(report_out, figures.get('reviews_over_time', ''))})",
        "",
        "### E. App Coverage",
        "",
        markdown_table(app_counts, 25),
        "",
        f"![App coverage]({report_relative_path(report_out, figures.get('app_coverage', ''))})",
        "",
        "### F. Category Coverage",
        "",
        markdown_table(category_counts, 20),
        "",
        f"![Category coverage]({report_relative_path(report_out, figures.get('category_coverage', ''))})",
        "",
        "### G. Missing Fields",
        "",
        "| Field | Missing or Blank Count | Missing Rate |",
        "|---|---:|---:|",
    ]

    for field, count in missing_counts.items():
        lines.append(f"| {field} | {int(count):,} | {pct(count, total)} |")

    lines.extend(
        [
            "",
            f"![Missing fields]({report_relative_path(report_out, figures.get('missing_fields', ''))})",
            "",
            "### H. Duplicate Review Detection",
            "",
            f"- Duplicate `review_id` rows flagged: {duplicate_id:,} ({pct(duplicate_id, total)}).",
            f"- Duplicate `app_id + review_text + rating + review_date` rows flagged: {duplicate_content:,} ({pct(duplicate_content, total)}).",
            f"- Duplicate text across all apps flagged: {duplicate_text:,} ({pct(duplicate_text, total)}).",
            "",
            f"![Duplicate summary]({report_relative_path(report_out, figures.get('duplicate_summary', ''))})",
            "",
            "### I. Language and Formatting Issues",
            "",
            f"- Non-English sampled reviews: {int(non_english.sum()):,} ({pct(non_english.sum(), sampled.sum())} of sampled rows).",
            f"- Reviews with emoji or high-codepoint symbols: {int(df['contains_emoji_or_symbol'].sum()):,} ({pct(df['contains_emoji_or_symbol'].sum(), total)}).",
            f"- Reviews with newline characters: {int(df['contains_newline'].sum()):,} ({pct(df['contains_newline'].sum(), total)}).",
            f"- Reviews with HTML-like text: {int(df['contains_html'].sum()):,} ({pct(df['contains_html'].sum(), total)}).",
            f"- Reviews with likely mojibake: {int(df['contains_mojibake'].sum()):,} ({pct(df['contains_mojibake'].sum(), total)}).",
            f"- Reviews that are mostly all caps: {int(df['is_all_caps'].sum()):,} ({pct(df['is_all_caps'].sum(), total)}).",
            "",
            markdown_table(lang_counts, 20),
            "",
            f"![Language distribution]({report_relative_path(report_out, figures.get('language_distribution', ''))})",
            "",
            "## 5. Data Quality Findings",
            "",
            "- The dataset has the fields needed for basic sentiment, topic, freshness, and app/category coverage analysis.",
            "- Short low-information reviews should be filtered or downweighted for topic modeling.",
            "- Multilingual content should be routed through language-specific analysis or filtered for English-only models.",
            "- Duplicate checks should run on every ingestion because repeated public-feed pulls can overlap.",
            "",
            "## 6. Risks / Limitations",
            "",
            "- Apple's public endpoints can change, throttle, or return fewer pages than requested.",
            "- The review feed is recent-first and is not a complete historical archive.",
            "- App seed selection can bias category coverage and rating mix.",
            "- User names should be treated as potentially sensitive if data is shared outside this local project.",
            "",
            "## 7. Recommendation for Next Pipeline Stage",
            "",
            f"Is this dataset strong enough for downstream use? {suitability}",
            "",
            "Recommended next stage: keep the recurring ingestion wrapper, expand app/category seeds as needed, then add sentiment analysis, topic modeling, and issue/request classification on top of the cleaned dataset.",
        ]
    )

    Path(report_out).write_text("\n".join(lines) + "\n", encoding="utf-8")


def missing_count(df: pd.DataFrame, column: str) -> int:
    if column not in df.columns:
        return len(df)
    series = df[column]
    if pd.api.types.is_numeric_dtype(series) or pd.api.types.is_datetime64_any_dtype(series):
        return int(series.isna().sum())
    return int((series.isna() | series.fillna("").astype(str).str.strip().eq("")).sum())


def markdown_table(series: pd.Series, max_rows: int = 20) -> str:
    rows = ["| Value | Count |", "|---|---:|"]
    for key, value in series.head(max_rows).items():
        rows.append(f"| {key} | {int(value)} |")
    return "\n".join(rows)


def pct(value: float, total: float) -> str:
    return f"{rate_number(value, total):.2%}"


def rate(value: float, total: float) -> float:
    return round(rate_number(value, total), 6)


def rate_number(value: float, total: float) -> float:
    if total == 0:
        return 0.0
    return float(value) / float(total)


def format_timestamp(value: Any) -> str:
    if pd.isna(value):
        return ""
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def report_relative_path(report_out: str, target_path: str) -> str:
    if not target_path:
        return ""
    return Path(os.path.relpath(target_path, start=Path(report_out).parent)).as_posix()
