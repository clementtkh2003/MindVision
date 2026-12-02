import os
import pandas as pd
import numpy as np
import tensorflow as tf
from transformers import AutoTokenizer, TFAutoModelForSequenceClassification
from sklearn.model_selection import train_test_split

# Define paths
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(BASE_DIR, "dataset")
MODEL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "bert_risk_model")

# Dataset filenames
ANXIETY_DATA = "Mental Health Data (Anxiety) by Michelle Belice Patricia.csv"
SENTIMENT_MH_DATA = "Sentiment Analysis for Mental Health by Suchintika Sarkar.csv"
SENTIMENT140_DATA = "Sentiment140.csv"

# Label mapping: 0=Low, 1=Medium, 2=Severe

def load_and_preprocess_data(sample_size=None):
    print("Loading datasets...")
    texts = []
    labels = []

    # 1. Load Mental Health Data (Anxiety)
    try:
        df_anxiety = pd.read_csv(os.path.join(DATA_DIR, ANXIETY_DATA))
        # All of these are from anxiety subreddit. Map to Medium Risk (1).
        df_anxiety = df_anxiety.dropna(subset=['post'])
        anxiety_texts = df_anxiety['post'].tolist()
        texts.extend(anxiety_texts)
        labels.extend([1] * len(anxiety_texts))
        print(f"Loaded {len(anxiety_texts)} anxiety posts.")
    except Exception as e:
        print(f"Error loading {ANXIETY_DATA}: {e}")

    # 2. Load Sentiment Analysis for Mental Health
    try:
        df_mh = pd.read_csv(os.path.join(DATA_DIR, SENTIMENT_MH_DATA))
        df_mh = df_mh.dropna(subset=['statement', 'status'])

        # Map statuses
        # Normal = 0
        # Stress, Anxiety, Depression = 1
        # Suicidal, Bipolar, Personality disorder = 2
        status_map = {
            'Normal': 0,
            'Stress': 1,
            'Anxiety': 1,
            'Depression': 1,
            'Suicidal': 2,
            'Bipolar': 2,
            'Personality disorder': 2
        }

        for index, row in df_mh.iterrows():
            stat = row['status']
            if stat in status_map:
                texts.append(row['statement'])
                labels.append(status_map[stat])
        print(f"Loaded records from {SENTIMENT_MH_DATA}.")
    except Exception as e:
        print(f"Error loading {SENTIMENT_MH_DATA}: {e}")

    # 3. Load Sentiment140
    try:
        # Sentiment140 has no headers. columns: target, ids, date, flag, user, text
        # 0 = negative, 4 = positive
        cols = ['target', 'ids', 'date', 'flag', 'user', 'text']
        # Read a smaller chunk if sample_size is provided because the file is huge (1.6M rows)
        if sample_size:
            df_s140 = pd.read_csv(os.path.join(DATA_DIR, SENTIMENT140_DATA), encoding='latin-1', names=cols, nrows=sample_size * 2)
        else:
            df_s140 = pd.read_csv(os.path.join(DATA_DIR, SENTIMENT140_DATA), encoding='latin-1', names=cols)

        df_s140 = df_s140.dropna(subset=['text', 'target'])

        # Map: 4 (pos) -> 0 (Low), 0 (neg) -> 1 (Medium)
        for index, row in df_s140.iterrows():
            if row['target'] == 4:
                texts.append(row['text'])
                labels.append(0)
            elif row['target'] == 0:
                texts.append(row['text'])
                labels.append(1)
        print(f"Loaded records from {SENTIMENT140_DATA}.")
    except Exception as e:
        print(f"Error loading {SENTIMENT140_DATA}: {e}")

    df_combined = pd.DataFrame({'text': texts, 'label': labels})

    # Optional: Subsample for faster training/demo purposes
    if sample_size and len(df_combined) > sample_size:
        print(f"Subsampling to {sample_size} records for faster training...")
        # Try to stratify
        try:
            df_combined, _ = train_test_split(df_combined, train_size=sample_size, stratify=df_combined['label'], random_state=42)
        except ValueError:
            # If a class has too few samples for stratification
            df_combined = df_combined.sample(n=sample_size, random_state=42)

    print(f"Total dataset size: {len(df_combined)}")
    print("Class distribution:")
    print(df_combined['label'].value_counts())

    return df_combined['text'].tolist(), df_combined['label'].tolist()

def encode_texts(tokenizer, texts, max_length=128):
    encodings = tokenizer(
        texts,
        truncation=True,
        padding='max_length',
        max_length=max_length,
        return_tensors='tf'
    )
    return dict(encodings)

def main():
    # Set hyper-parameters
    MODEL_NAME = 'distilbert-base-uncased'
    MAX_LENGTH = 128
    BATCH_SIZE = 16
    EPOCHS = 3
    # Use a small sample size for demonstration/rapid prototype
    SAMPLE_SIZE = 3000

    print("Step 1: Loading Data...")
    texts, labels = load_and_preprocess_data(sample_size=SAMPLE_SIZE)

    # Split into train and validation (80% / 20%)
    train_texts, val_texts, train_labels, val_labels = train_test_split(texts, labels, test_size=0.2, random_state=42)

    print("Step 2: Tokenizing Data...")
    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)

    train_encodings = encode_texts(tokenizer, train_texts, MAX_LENGTH)
    val_encodings = encode_texts(tokenizer, val_texts, MAX_LENGTH)

    train_labels = tf.convert_to_tensor(train_labels)
    val_labels = tf.convert_to_tensor(val_labels)

    # Create tf.data.Dataset
    train_dataset = tf.data.Dataset.from_tensor_slices((train_encodings, train_labels)).shuffle(len(train_texts)).batch(BATCH_SIZE)
    val_dataset = tf.data.Dataset.from_tensor_slices((val_encodings, val_labels)).batch(BATCH_SIZE)

    print("Step 3: Building Model...")
    # 3 Labels: Low (0), Medium (1), Severe (2)
    model = TFAutoModelForSequenceClassification.from_pretrained(MODEL_NAME, num_labels=3)

    optimizer = tf.keras.optimizers.Adam(learning_rate=5e-5)
    loss = tf.keras.losses.SparseCategoricalCrossentropy(from_logits=True)
    metrics = ['accuracy']

    model.compile(optimizer=optimizer, loss=loss, metrics=metrics)

    print("Step 4: Training Model...")
    model.fit(
        train_dataset,
        validation_data=val_dataset,
        epochs=EPOCHS
    )

    print(f"Step 5: Saving Model to {MODEL_DIR}...")
    os.makedirs(MODEL_DIR, exist_ok=True)
    model.save_pretrained(MODEL_DIR)
    tokenizer.save_pretrained(MODEL_DIR)

    print("Training complete and model saved successfully.")

if __name__ == "__main__":
    main()
