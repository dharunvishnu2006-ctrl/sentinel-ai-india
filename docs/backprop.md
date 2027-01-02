# Backpropagation on paper (v2 B7)

## The MSE gradient for one weight
Loss = (1/n) × Σ(w × xᵢ − yᵢ)²
Step 1: dL/dw = (1/n) × Σ 2(w × xᵢ − yᵢ) × d/dw(w × xᵢ − yᵢ)
Step 2: chain rule: d/dw(w × xᵢ − yᵢ) = xᵢ
Step 3: dL/dw = (2/n) × Σ(w × xᵢ − yᵢ) × xᵢ
The factor 2 comes from differentiating the square.

## The chain
Forward: Features → Score → Softmax → Loss
Backward: Loss → Softmax → Score → Features
Softmax + cross-entropy: the gradient for each score is p − y.