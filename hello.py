def check(a,b):
    return a,b
print(check(5,6))
print(check(10,20))


def greet(name="Bro"):
    return f"Hello, {name}!"
print(greet())
print(greet("Alice"))


def avg(*x):
    return sum(x) / len(x)
print(avg(45, 67, 87))
print(avg(56, 90, 12, 56))