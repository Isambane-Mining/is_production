# Copyright (c) 2026, Isambane Mining (Pty) Ltd and contributors
# For license information, please see license.txt
"""Rebuild digit_model.npz, the handwritten-digit classifier used by sheet_reader.

Not needed to run the app: the trained weights are committed. Run this only to
retrain, for example after adding your own labelled digits.

    git clone --depth 1 https://github.com/fgnt/mnist /tmp/mnist     # the MNIST files
    pip install scikit-learn scipy
    python train_digit_model.py /tmp/mnist

A 784-256-10 network trained on MNIST's 60,000 digits plus a slightly rotated,
sheared, thickened and thinned copy of each (to look more like pen on a
scanned form). Takes about 2 minutes; about 98% on MNIST's test set.
Only the weights are saved, so the app needs just numpy to use them.
"""

import gzip
import sys
from pathlib import Path

import numpy as np


def load(folder: Path, name: str, offset: int) -> np.ndarray:
	return np.frombuffer(gzip.open(folder / name).read(), np.uint8, offset=offset)


def augment(images: np.ndarray, rng) -> np.ndarray:
	from scipy import ndimage

	out = np.empty_like(images)
	for i, image in enumerate(images):
		angle = np.deg2rad(rng.uniform(-12, 12))
		scale = rng.uniform(0.85, 1.1)
		shear = rng.uniform(-0.25, 0.25)
		m = np.array([[np.cos(angle), -np.sin(angle) + shear], [np.sin(angle), np.cos(angle)]]) / scale
		centre = np.array([14, 14])
		moved = ndimage.affine_transform(image.astype(float), m, offset=centre - m @ centre + rng.uniform(-1.5, 1.5, 2), order=1)
		r = rng.random()
		if r < 0.25:
			moved = ndimage.grey_dilation(moved, size=(2, 2))
		elif r < 0.4:
			moved = ndimage.grey_erosion(moved, size=(2, 2))
		out[i] = np.clip(moved, 0, 255)
	return out


def main(mnist_folder: str):
	from sklearn.neural_network import MLPClassifier

	folder = Path(mnist_folder)
	x_train = load(folder, "train-images-idx3-ubyte.gz", 16).reshape(-1, 28, 28)
	y_train = load(folder, "train-labels-idx1-ubyte.gz", 8)
	x_test = load(folder, "t10k-images-idx3-ubyte.gz", 16).reshape(-1, 784) / 255.0
	y_test = load(folder, "t10k-labels-idx1-ubyte.gz", 8)

	rng = np.random.default_rng(0)
	x = np.concatenate([x_train, augment(x_train, rng)]).reshape(-1, 784) / 255.0
	y = np.concatenate([y_train, y_train])

	model = MLPClassifier(
		hidden_layer_sizes=(256,), alpha=1e-4, batch_size=256, max_iter=25, random_state=0, early_stopping=True, n_iter_no_change=4
	)
	model.fit(x, y)
	print(f"MNIST test accuracy: {model.score(x_test, y_test):.4f}")

	(w1, w2), (b1, b2) = model.coefs_, model.intercepts_
	target = Path(__file__).with_name("digit_model.npz")
	np.savez_compressed(target, W1=w1.astype(np.float32), b1=b1.astype(np.float32), W2=w2.astype(np.float32), b2=b2.astype(np.float32))
	print(f"Saved {target}")


if __name__ == "__main__":
	main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/mnist")
