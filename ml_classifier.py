import math
import re
from collections import Counter, defaultdict

# Lightweight Multinomial Naive Bayes classifier.
# It is trained at startup from a small labeled expense corpus so it
# works on Vercel without adding NumPy/scikit-learn dependencies.
TRAINING_DATA = {
    "Food": [
        "restaurant cafe coffee pizza burger biryani chicken roti dal meal food bakery",
        "restaurant dining lunch dinner breakfast waiter table bill",
        "pizza burger fries sandwich pasta cafe coffee",
        "biryani chicken mutton kebab naan roti curry",
        "restaurant swiggy zomato food delivery",
        "bakery cake bread pastry cookies",
        "tea coffee cappuccino espresso cafe",
        "hotel restaurant dining meal",
        "ice cream dessert sweets bakery",
        "food court thali dosa idli",
    ],
    "Groceries": [
        "grocery supermarket vegetables fruits milk rice flour sugar",
        "dmart grocery shopping household groceries",
        "fresh vegetables potato tomato onion fruit",
        "milk curd butter bread eggs grocery",
        "rice wheat flour pulses dal cooking oil",
        "supermarket household cleaning detergent",
        "bigbasket grocery order",
        "blinkit groceries milk vegetables",
        "reliance fresh supermarket grocery",
        "vegetable fruit market grocery",
    ],
    "Shopping": [
        "clothing shirt jeans trousers dress fashion",
        "shoes sandals footwear shopping",
        "amazon electronics shopping order",
        "flipkart shopping product order",
        "myntra fashion clothing",
        "mall retail store shopping",
        "watch bag wallet shopping",
        "mobile accessories headphones shopping",
        "shirt jacket t shirt clothing store",
        "fashion mall apparel purchase",
    ],
    "Travel": [
        "uber taxi ride trip fare",
        "ola cab ride travel",
        "rapido bike ride fare",
        "petrol diesel fuel station",
        "metro railway train ticket",
        "flight airline airport ticket",
        "bus ticket travel",
        "parking toll highway travel",
        "cab taxi transportation",
        "fuel petrol diesel pump",
    ],
    "Healthcare": [
        "pharmacy medicine tablets prescription",
        "hospital doctor consultation",
        "clinic medical treatment",
        "apollo pharmacy healthcare",
        "diagnostic lab blood test",
        "medical store medicine",
        "health checkup doctor",
        "chemist pharmacy tablets",
        "hospital surgery treatment",
        "medicine injection healthcare",
    ],
    "Bills": [
        "electricity bill utility payment",
        "water bill municipal payment",
        "gas bill cooking gas payment",
        "internet broadband bill",
        "mobile recharge jio airtel vi",
        "telephone bill recharge",
        "dth cable tv bill",
        "utility bill monthly payment",
        "electricity water gas payment",
        "broadband internet recharge",
    ],
    "Entertainment": [
        "movie cinema ticket",
        "netflix subscription streaming",
        "spotify music subscription",
        "theatre movie entertainment",
        "game gaming purchase",
        "concert event ticket entertainment",
        "music subscription",
        "cinema popcorn movie",
        "ott streaming subscription",
        "entertainment park ticket",
    ],
    "Other": [
        "office stationery printing documents",
        "courier delivery service",
        "government fee payment",
        "miscellaneous expense",
        "professional service fee",
        "repair maintenance service",
        "education course fee",
        "school college fee",
        "donation charity",
        "other miscellaneous payment",
    ],
}


def _tokenize(text):
    return re.findall(r"[a-z0-9]+", text.lower())


class ExpenseNaiveBayes:
    def __init__(self, training_data):
        self.class_counts = Counter()
        self.word_counts = defaultdict(Counter)
        self.total_words = Counter()
        self.vocabulary = set()
        self._fit(training_data)

    def _fit(self, training_data):
        for label, examples in training_data.items():
            self.class_counts[label] = len(examples)
            for example in examples:
                tokens = _tokenize(example)
                self.word_counts[label].update(tokens)
                self.total_words[label] += len(tokens)
                self.vocabulary.update(tokens)

        self.total_examples = sum(self.class_counts.values())

    def predict(self, text):
        tokens = _tokenize(text)
        if not tokens:
            return "Other", 0.0

        scores = {}
        vocab_size = max(len(self.vocabulary), 1)

        for label in self.class_counts:
            # Laplace smoothing prevents unseen words from zeroing a class.
            log_prob = math.log(self.class_counts[label] / self.total_examples)
            denominator = self.total_words[label] + vocab_size

            for token in tokens:
                count = self.word_counts[label][token]
                log_prob += math.log((count + 1) / denominator)

            scores[label] = log_prob

        max_score = max(scores.values())
        exp_scores = {label: math.exp(score - max_score) for label, score in scores.items()}
        total = sum(exp_scores.values())
        probabilities = {label: value / total for label, value in exp_scores.items()}

        label = max(probabilities, key=probabilities.get)
        return label, probabilities[label]


MODEL = ExpenseNaiveBayes(TRAINING_DATA)
