import sys
from pathlib import Path
import json

# PLACEHOLDER FOR COPY/PASTE
#: {
#                "response": 
#                "error":
#                "catchable":
#            },

class VeylInternalSystemError(Exception):
    # raised instead of printing a traceback when Veyl runs with force_raise (external API access)
    pass

class handle:
    def __init__(self, data):
        self.__dict__ = data
        self.meta = {
            # ALL OF THE FOLLOWING ERROR CODES FROM 1-70 ARE PRE EXISTING ERROR CODES BEFORE 1.0 5
            # ERROR CODES ABOVE IT ARE UPDATED/ADDED ERRORS TO THE PROGRAMMING LANGUAGE
            # main important errors
            1: {
                "response": "SyntaxError: Instruction `{arg1}` is not a valid syntax",
                "error": "SyntaxError",
                "catchable": False
            },
            2: {
                "response": "ValueError: Give value is invalid",
                "error": "ValueError",
                "catchable": True
            },
            3: {
                "response": "TypeError: Invalid type for instruction `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            4: {
                "response": "ZeroDivisionError: Cannot divide from 0",
                "error": "ZeroDivisionError",
                "catchable": True
            },
            5: {
                "response": "ModuleError: Module `{arg1}` is not found",
                "error": "ModuleError",
                "catchable": False
            },
            6: {
                "response": "SyntaxError: Given built in function `{arg1}` is not found",
                "error": "SyntaxError",
                "catchable": False
            },
            7: {
                "response": "MemoryError: Maximum memory is reached",
                "error": "MemoryError",
                "catchable": True
            },
            8: {
                "response": "SyntaxError: Built in method `{arg1}` is not found",
                "error": "SyntaxError",
                "catchable": False
            },
            9: {
                "response": "SyntaxError: No starting curly braces `{` at the start of an code block",
                "error": "SyntaxError",
                "catchable": False
            },
            10: {
                "response": "ParsingError: This is mostly Veyl's' source code fault and not a problem within your Veyl program",
                "error": "ParsingError",
                "catchable": False
            },
            # Errors from keywords
            11: {
                "response":  "TypeError: Expected value type of condition is `bool` but got `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            12: {
                "response": "TypeError: Function `{arg1}` takes {arg2} amount of arguments, but {arg3} is given",
                "error": "TypeError",
                "catchable": True
            },
            13: {
                "response": "TypeError: Class method `{arg1}` takes {arg2} amount of arguments, but {arg3} is given",
                "error": "TypeError",
                "catchable": True
            },
            14: {
                "response": "IndexError: Length of `{arg1}` is `{arg2}` but `{arg3}` is out of range",
                "error": "IndexError",
                "catchable": True
            },
            15: {
                "response": "TypeError: Given variable `{arg1}` is not a list -> type `{arg2}`",
                "error": "TypeError",
                "catchable": True
            },
            16: {
                "response": "NameError: Inherited parent class `{arg1}` is not found in child class `{arg2}`",
                "error": "NameError",
                "catchable": True
            },
            17: {
                "response": "NameError: Method `{arg1}` is not found with in class `{arg2}",
                "error": "NameError",
                "catchable": True
            },
            18: {
                "response": "NameError: Name `{arg1}` is not a defined variable",
                "error": "NameError",
                "catchable": True
            },
            19: {
                "response": "SyntaxError: Syntax `break` is currently not inside a loop",
                "error": "SyntaxError",
                "catchable": False
            },
            20: {
                "response": "SyntaxError: Syntax `continue` is currently not inside a loop",
                "error": "SyntaxError",
                "catchable": False
            },
            21: {
                "response": "NameError: Name `{arg1}` is not a defined global variable",
                "error": "NameError",
                "catchable": True
            },
            22: {
                "response": "SyntaxError: Invalid use case of `else if` syntax, no if-statement starting line",
                "error": "SyntaxError",
                "catchable": False
            },
            23: {
                "response": "SyntaxError: invalid else statement syntax use, no if and/or else if statement use before else",
                "error": "SyntaxError",
                "catchable": False
            },
            24: {
                "response": "NameError: Error name `{arg1}` is not an available error name",
                "error": "NameError",
                "catchable": True
            },
            25: {
                "response": "SyntaxError: Invalid catch syntax, no attempt statement was found before catch was parsed",
                "error": "SyntaxError",
                "catchable": False
            },
            26: {
                "response": 'SyntaxError: Invalid name for error `{arg1}`, given must end with a "Error" suffix',
                "error": "SyntaxError",
                "catchable": False
            },
            27: {
                "response": "SyntaxError: Invalid given arguments for `throw` keyword",
                "error": "SyntaxError",
                "catchable": False
            },
            28: {
                "response": "ModuleError: Cannot access directory `{arg1}`, it's not an available directory, perhaps try a different directory",
                "error": "ModuleError",
                "catchable": True
            },
            29: {
                "response": "ModuleError: Module `{arg1}` is not found",
                "error": "ModuleError",
                "catchable": True
            },
            30: {
                "response": "SyntaxError: Keyword `rename` requires `as` to split both library and renamed library name, but got `{arg1}`",
                "error": "SyntaxError",
                "catchable": False
            },
            31: {
                "response": "SyntaxError: Cannot convert `{arg1}` to `{arg2}` due to containing a special character",
                "error": "SyntaxError",
                "catchable": False
            },
            32: {
                "response": "NameError: Given host `{arg1}` is not a variable",
                "error": "NameError",
                "catchable": True
            },
            33: {
                "response": "NameError: Name `{arg1}` is not a defined host variable",
                "error": "NameError",
                "catchable": True
            },
            34: {
                "response": "NameError: Name `{arg1}` is not defined with in `{arg2}` syncronization group",
                "error": "NameError",
                "catchable": True
            },
            35: {
                "response": "TypeError: No such file type named `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            36: {
                "response": "ValueError: Name `{arg1}` contains a special character the function couldn't support",
                "error": "ValueError",
                "catchable": True
            },
            # Built In Functions
            37: {
                "response": "ValueError: Value `{arg1}` cannot be evaluated",
                "error": "ValueError",
                "catchable": True
            },
            38: {
                "response": "TypeError: Second given argument to sort() is not a boolean value",
                "error": "TypeError",
                "catchable": True
            },
            39: {
                "response": "TypeError: sort() expected 2 arguments, but got `{arg1}` arguments instead",
                "error": "TypeError",
                "catchable": True
            },
            40: {
                "response": "TypeError: sort() 1st given argument is not a list",
                "error": "TypeError",
                "catchable": True
            },
            41: {
                "response": "ValueError: Given value `{arg1}` is not a list",
                "error": "ValueError",
                "catchable": True
            },
            42: {
                "response": "TypeError: Expected arguments for dict() are `2` but got `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            43: {
                "response": "TypeError: Both arguments must be at the same length",
                "error": "TypeError",
                "catchable": True
            },
            44: {
                "response": "ValueError: `{arg1}` is an invalid number system type",
                "error": "ValueError",
                "catchable": True
            },
            45: {
                "response": "SyntaxError: Invalid parameter for num() function",
                "error": "SyntaxError",
                "catchable": False
            },
            46: {
                "response": "ValueError: Cannot print out content `{arg1}`",
                "error": "ValueError",
                "catchable": True
            },
            47: {
                "response": "TypeError: range() 1st argument is not a interger",
                "error": "TypeError",
                "catchable": True
            },
            48: {
                "response": "TypeError: range() 2nd argument `{arg1}` is not an interger",
                "error": "TypeError",
                "catchable": True
            },
            49: {
                "response": "TypeError: range() 3rd argument `{arg1}` is not an interger",
                "error": "TypeError",
                "catchable": True
            },
            # Methods
            50: {
                "response": "ValueError: Can't push variable as it is not a list",
                "error": "ValueError",
                "catchable": True
            },
            51: {
                "response": "TypeError: Cannot evaluate expression `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            52: {
                "response": "TypeError: Given variable or value type is not a set",
                "error": "TypeError",
                "catchable": True
            },
            53: {
                "response": "ValueError: The data type given of the variable `{arg1}` -> `{arg2}` is not a set",
                "error": "ValueError",
                "catchable": True
            },
            54: {
                "response": "SyntaxError: cap() method doesn't support any arguments",
                "error": "SyntaxError",
                "catchable": False
            },
            55: {
                "response": "TypeError: Given value `{arg1}` is not a string",
                "error": "TypeError",
                "catchable": True
            },
            56: {
                "response": "TypeError: low() method doesn't expext an argument, but `{arg1}` is given",
                "error": "TypeError",
                "catchable": True
            },
            57: {
                "response": "TypeError: `{arg1}` expected a string argument, not `{arg2}`",
                "error": "TypeError",
                "catchable": True
            },
            58: {
                "response": "ValueError: `{arg1}` can't be converted into `{arg2}`",
                "error": "ValueError",
                "catchable": True
            },
            59: {
                "response": "SyntaxError: Invalid expression of pop() !-> `{arg1}`",
                "error": "SyntaxError",
                "catchable": False
            },
            60: {
                "response": "IndexError: pop() index is out of range",
                "error": "IndexError",
                "catchable": True
            },
            61: {
                "response": "TypeError: `{arg1}` is not a list" ,
                "error": "TypeError",
                "catchable": True
            },
            # Calling Errors
            62: {
                "response": "NameError: Name `{arg1}` is not a defined class",
                "error": "NameError",
                "catchable": True
            },
            63: {
                "response": "NameError: Name `{arg1}` is not a defined function",
                "error": "NameError",
                "catchable": True
            },
            64: {
                "response": "NameError: Name `{arg1}` is not a defined class method for `{arg2}`",
                "error": "NameError",
                "catchable": True
            },
            65: {
                "response": "LocalBoundError: Function `{arg1}` cannot be access within the local function scope",
                "error": "LocalBoundError",
                "catchable": True
            },
            66: {
                "response": "TypeError: Given argument `{arg1}` can't be passed through to `{arg2}`",
                "error": "TypeError",
                "catchable": True
            },
            # Others
            67: {
                "response": "TypeError: `{arg1}` cannot be created without an ending `{arg2}` bracket/parenthesis",
                "error": "TypeError",
                "catchable": True
            },
            68: {
                "response": "SyntaxError: {arg1}",
                "error": "SyntaxError",
                "catchable": False
            },
            69: {
                "response": "TypeError: {arg1}",
                "error": "TypeError",
                "catchable": True
            },
            70: {
                "response": "ValueError: {arg1}",
                "error": "ValueError",
                "catchable": True
            },
            # Newly added, 70 and above
            71: {
                "response": "AccessError: Method `{arg1}` in class `{arg2}` is private and cannot be called from outside the class",
                "error": "AccessError",
                "catchable": False
            },
            72: {
                "response": "SyntaxError: Function `{arg1}` has an invalid parameter name `{arg2}`",
                "error": "SyntaxError",
                "catchable": False
            },
            73: {
                "response": "FileNotFoundError: File `{arg1}` does not exist",
                "error": "FileNotFoundError",
                "catchable": True
            },
            74: {
                "response": "SyntaxError: Given index cannot be empty",
                "error": "SyntaxError",
                "catchable": False
            },
            75: {
                "response": "KeyError: Key `{arg1}` is not in dictionary map `{arg2}`",
                "error": "KeyError",
                "catchable": True
            },
            76: {
                "response": "IndexError: Slice index `{arg1}` is out of range",
                "error": "IndexError",
                "catchable": True
            },
            77: {
                "response": "TypeError: Slice index type must be intergers",
                "error": "TypeError",
                "catchable": True
            },
            78: {
                "response": "RecursionError",
                "error": "RecursionError",
                "catchable": True
            },
            79: {
                "response": "AccessError: Attribute `{arg1}` is private",
                "error": "AccessError",
                "catchable": False
            },
            80: {
                "response": "AccessError: Attribute `{arg1}` is protected",
                "error": "AccessError",
                "catchable": False
            },
            81: {
                "response": "TypeError: Can not inherit from a non-class object `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            82: {
                "response": "CircularError: Module `{arg1}` and `{arg2}` involves indefinite circular omports with each other",
                "error": "CircularError",
                "catchable": True
            },
            83: {
                "response": "CircularError: Indefinite circular inheritance detected between class `{arg1}` and `{arg2}`",
                "error": "CircularError",
                "catchable": True
            },
            84: {
                "response": "NameError: Parent class `{arg1}` does not have the defined method `{arg2}`",
                "error": "NameError",
                "catchable": True
            },
            85: {
                "response": "SyntaxError: Invalid for loop syntax",
                "error": "SyntaxError",
                "catchable": False
            },
            86: {
                "response": "SyntaxError: Invalid while loop condition syntax",
                "error": "SyntaxError",
                "catchable": False
            },
            87: {
                "response": "TypeError: for-loops requires a iterable value, but got `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            88: {
                "response": "ValueError: Conditions must return a boolean, but got `{arg1}`",
                "error": "ValueError",
                "catchable": True
            },
            89: {
                "response": "SyntaxError: Keyword `return` cannot be used outside a function",
                "error": "SyntaxError",
                "catchable": False
            },
            90: {
                "response": "TypeError: Return value `{arg1}` cannot be converted into return-type `{arg2}`",
                "error": "TypeError",
                "catchable": True
            },
            91: {
                "response": "SyntaxError: Invalid return expression",
                "error": "SyntaxError",
                "catchable": False
            },
            92: {
                "response": "NameError: Assignments and variable declaration requires a variable name",
                "error": "NameError",
                "catchable": True
            },
            93: {
                "response": "AccessError: Cannot modify constant variable `{arg1}`",
                "error": "AccessError",
                "catchable": False
            },
            94: {
                "response": "ValueError: Given parameter length is insuffucient for function `{arg1}`",
                "error": "ValueError",
                "catchable": True
            },
            95: {
                "response": "ValueError: Given parameter length is excessive for functuon `{arg1}`",
                "error": "ValueError",
                "catchable": True
            },
            96: {
                "response": "TypeError: split() expects a string literal argument type, but got `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            97: {
                "response": "TypeError: replace() expects a string literal type arguments",
                "error": "TypeError",
                "catchable": True
            },
            98: {
                "response": "TypeError: Cannot modify unmutable strings `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            99: {
                "response": "ValueError: Expected `type` value for instances 2nd argument, but got `{arg1}`",
                "error": "ValueError",
                "catchable": True
            },
            100: {
                "response": "FileExistsError: Cannot create file `{arg1}`, as file name is already in used",
                "error": "FileExistsError",
                "catchable": True
            },
            101: {
                "response": "TypeError: Function `{arg1}` expects a `{arg2}` argument type, but got `{arg3}`",
                "error": "TypeError",
                "catchable": True
            },
            102: {
                "response": "CPIMError: Custom Module Inject `{arg1}` must have a method named `process` for both the module and the interpreter to communicate and pass through each others instructions and data",
                "error": "CPIMError",
                "catchable": False
            },
            103: {
                "response": "CPIMError: This is not likely an Error by the program, but more likely a bug within the module `{arg1}` trying to handle code line `{arg2}`",
                "error": "CPIMError",
                "catchable": True
            },
            104: {
                "response": "CPIMError: Custom Module Inject `{arg1}` passed `{arg2}` back to The Veyl Library Handler that cannot be parsed",
                "error": "CPIMError",
                "catchable": True
            },
            105: {
                "response": "ValueError: Invalid literal for `{arg1}` with base 10: `{arg2}`",
                "error": "ValueError",
                "catchable": True
            },
            106: {
                "response": "ValueError: Could not convert {arg1} to `{arg2}`",
                "error": "ValueError",
                "catchable": True
            },
            107: {
                "response": "TypeError: Given value type `{arg2}` cannot be converted to `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            108: {
                "response": "AttributeError: Attribute `{arg1}` not found in class object `{arg2}`",
                "error": "AttributeError",
                "catchable": True
            },
            109: {
                "response": "SyntaxError: Functions and Method parameters expects a ending `)` parenthesis, but got none.",
                "error": "SyntaxError",
                "catchable": False
            },
            110: {
                "response": "TypeError: Array needs 2nd argument `type` for conversion to be complete",
                "error": "TypeError",
                "catchable": True
            },
            111: {
                "response": "TypeError: Vector needs 2nd argument `type` for conversion to be complete",
                "error": "TypeError",
                "catchable": True
            },
            112: {
                "response": "TypeError: Map needs 2nd and 3rd argument `key_type` and `value_type` for conversion to be complete",
                "error": "TypeError",
                "catchable": True
            },
            113: {
                "response": "TypeError: Map needs 3rd argument `value_type` for conversion to be complete",
                "error": "TypeError",
                "catchable": True
            },
            114: {
                "response": "TypeError: Datatype {arg1} does not exist",
                "error": "TypeError",
                "catchable": True
            },
            115: {
                "response": "SSEError: Cannot create or modify `{arg1}` as a Deep System Accesor or Library Accesor SSE values",
                "error": "SSEError",
                "catchable": False
            },
            116: {
                "response": "NameError: Invalid characters found in the name while declaring a variable",
                "error": "NameError",
                "catchable": True
            },
            # 1.0.9 error refinement for bug fixes, the same version that added catchable type errors
            117: {
                "response": "AccessError: Cannot add or remove items from an constant iterable or an tuple/array",
                "error": "AccessError",
                "catchable": False
            },
            118: {
                "response": "AccessError: Cannot add or remove keys from a immutable Hash Map.",
                "error": "AccessError",
                "catchable": False
            },
            119: {
                "response": "TypeError: zip() expects an iterable argument, but got `{arg1}` type from `{arg2}`",
                "error": "TypeError",
                "catchable": True
            },
            120: {
                "response": "TypeError: cannot reverse value `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            121: {
                "response": "TypeError: invalid {arg1} default argument `{arg2}`",
                "error": "TypeError",
                "catchable": True
            },
            122: {
                "response": "TypeError: {arg1}() expects it's iterable to have all valid interger/float value elements, but found none",
                "error": "TypeError",
                "catchable": True
            },
            123: {
                "response": "TypeError: method/function `{arg1}` expects a dictionary or a hash map type value, but got `{arg2}`",
                "error": "TypeError",
                "catchable": True
            },
            124: {
                "response": "ValueError: Invalid value found while finding the length of the given value `{arg1}`",
                "error": "ValueError",
                "catchable": True
            },
            125: {
                "response": "SyntaxError: Cannot execute `case` branch that is outside a match-case statement",
                "error": "SyntaxError",
                "catchable": False
            },
            126: {
                "response": "SyntaxError: Invalid `match` syntax, `{arg1}`",
                "error": "SyntaxError",
                "catchable": False
            },
            127: {
                "response": "SyntaxError: Invalid `case` conditional syntax, `{arg1}`",
                "error": "SyntaxError",
                "catchable": False
            },
            128: {
                "response": "SyntaxError: Invalid syntax `{arg1}`, match expects a case keyword prefix",
                "error": "SyntaxError",
                "catchable": False
            },
            129: {
                "response": "SyntaxError: Invalid conditional syntax, requires a enclosing parenthesis for condition `{arg1}`",
                "error": "SyntaxError",
                "catchable": False
            },
            130: {
                "response": "SyntaxError: invalid fallthrough statement found outside of match-case block",
                "error": "SyntaxError",
                "catchable": False
            },
            131: {
                "response": "SyntaxError: `do` keyword syntax detected lacking `while` loop statement and condition",
                "error": "SyntaxError",
                "catchable": False
            },
            132: {
                "response": "TypeError: open() function expects an argument length below or equal to 3, but got `{arg1}` length",
                "error": "TypeError",
                "catchable": False
            },
            133: {
                "response": "TypeError: open() function expects an argument length above or equal to 2, but got `{arg1}`",
                "error": "TypeError",
                "catchable": False
            },
            134: {
                "response": "TypeError: given mode `{arg1}` is not a valid mode",
                "error": "TypeError",
                "catchable": True
            },
            135: {
                "response": "IsADirectoryError: Given path `{arg1}` was opened as an directory without a file",
                "error": "IsADirectoryError",
                "catchable": True
            },
            136: {
                "response": "NotADirectoryError: Given directory path `{arg1}` is not a valid directory path",
                "error": "NotADirectoryError",
                "catchable": True
            },
            137: {
                "response": "PermissionError: Cannot open file `{arg1}` due to operating system permission issues",
                "error": "PermissionError",
                "catchable": True
            },
            138:  {
                "response": "OSError: Cannot open file `{arg1}` due to some operating system issues",
                "error": "OSError",
                "catchable": True
            },
            139: {
                "response": "AccessError: Cannot access any valid value matching with an instance, `{arg1}`",
                "error": "AccessError",
                "catchable": False
            },
            
            140: {
                "response": "SyntaxError: Function `{arg1}` has parameter `{arg2}` without a default value after a parameter that has one",
                "error": "SyntaxError",
                "catchable": False
            },
            141: {
                "response": "SyntaxError: Parameter `{arg1}` of function `{arg2}` has `=` but no default value (use `=...` for a placeholder)",
                "error": "SyntaxError",
                "catchable": False
            },
            
            # keyword arguments in calls (f(a, c=val)), yield / generators
            142: {
                "response": "SyntaxError: Positional argument follows keyword argument in call to function `{arg1}`",
                "error": "SyntaxError",
                "catchable": False
            },
            143: {
                "response": "TypeError: Function `{arg1}` got an unexpected keyword argument `{arg2}`",
                "error": "TypeError",
                "catchable": True
            },
            144: {
                "response": "TypeError: Function `{arg1}` got multiple values for argument `{arg2}`",
                "error": "TypeError",
                "catchable": True
            },
            145: {
                "response": "TypeError: Function `{arg1}` is missing a value for required argument `{arg2}`",
                "error": "TypeError",
                "catchable": True
            },
            146: {
                "response": "SyntaxError: Keyword `yield` can only be used inside a function",
                "error": "SyntaxError",
                "catchable": False
            },
            147: {
                "response": "SyntaxError: Class method `{arg1}` contains `yield`, generator methods are not supported (use a normal function)",
                "error": "SyntaxError",
                "catchable": False
            },
            148: {
                "response": "TypeError: next() expects a generator as its first argument, but got `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            149: {
                "response": "StopIterationError: Generator `{arg1}` has no more values to yield",
                "error": "StopIterationError",
                "catchable": True
            },
            150: {
                "response": "GeneratorError: Generator `{arg1}` is already running",
                "error": "GeneratorError",
                "catchable": True
            },
            
            # Function expansion
            151: {
                "response": "TypeError: count expects string and iterable type argument, but got `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            152: {
                "response": "ValueError: Invalid or overlapping element range configuration `{arg1}`",
                "error": "ValueError",
                "catchable": True
            },
            153: {
                "response": "TypeError: Cannot convert value into the specified container type: {arg1}",
                "error": "TypeError",
                "catchable": True
            },
            154: {
                "response": "SyntaxError: Cannot mix ranged and non-ranged element type declarations `{arg1}`",
                "error": "SyntaxError",
                "catchable": False
            },
            155: {
                "response": "SyntaxError: `.{arg1}()` is no longer a method, use the built in function `{arg1}(value, ...)`",
                "error": "SyntaxError",
                "catchable": False
            },
            156: {
                "response": "TypeError: {arg1}() expects {arg2} argument(s), but got {arg3}",
                "error": "TypeError",
                "catchable": True
            },
            157: {
                "response": "TypeError: update() expects its 2nd argument to be a list of dictionaries or hash maps, but got `{arg1}` at index `{arg2}`",
                "error": "TypeError",
                "catchable": True
            },
            158: {
                "response": "TypeError: `inject` keyword expects an object to inject to, but `{arg1}` is not an object type",
                "error": "TypeError",
                "catchable": True
            },
            159: {
                "response": "TypeError: invalid name for value type in inject keyword, `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            160: {
                "response": "TypeError: `{arg1}` expects a class object argument, but got `{arg2}` instead",
                "error": "TypeError",
                "catchable": True
            },
            
            

            1000: {
                "response": "InternalError: This error is caused by an Error that was unable to handle by Veyl's current error handler, and was passed through Python exceptions\nThis is not a problem within the users code, but most likely a problem with Veyl's system itself\n\
            Error Type: {arg1}\n\
            Error Message: {arg2}",
                "error": "InternalError",
                "catchable": False
            },
            # library error metadatas goes way beyond, to error code 1001
            1001: {
                "response": "TypeError: `string` library always expects its first arguments to be a string, but got `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            1002: {
                "response": "TypeError: `string.decode_ascii` expects a int vector for ascii numbers, not `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            1003: {
                "response": "TypeError: `string.mask` expects an interger 2nd argument, but got `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            1004: {
                "response": "TypeError: `string.find_encloser` expects all arguments to be string, but got either `{arg1}` or `{arg2}`",
                "error": "TypeError",
                "catchable": True
            },
            1005: {
                "response": "SyntaxError: Invalid syntax for library calls, `{arg1}`",
                "error": "SyntaxError",
                "catchable": False
            },
            1006: {
                "response": "TypeError: sys expects a string value, but got `{arg1}` type",
                "error": "TypeError",
                "catchable": True
            },
            # algokit library (bil_helper/algokit.py)
            1007: {
                "response": "TypeError: `algokit.algo` expects the algorithm name (a string) as its first argument, but got `{arg1}`",
                "error": "TypeError",
                "catchable": True
            },
            1008: {
                "response": "NameError: Algorithm `{arg1}` is not found in `algokit`.{arg2} Use algokit.algo(\"list\") to see all of them",
                "error": "NameError",
                "catchable": True
            },
            1009: {
                "response": "TypeError: `algokit` algorithm `{arg1}` was called with the wrong arguments: {arg2}. Use algokit.algo(\"help\", \"{arg1}\") to see what it takes",
                "error": "TypeError",
                "catchable": True
            },
            1010: {
                "response": "ValueError: `algokit` algorithm `{arg1}` rejected its input: {arg2}",
                "error": "ValueError",
                "catchable": True
            },
            1011: {
                "response": "TypeError: `algokit` algorithm `{arg1}` can not work with the given data: {arg2}",
                "error": "TypeError",
                "catchable": True
            },
            1012: {
                "response": "ValueError: `algokit` algorithm `{arg1}` failed on the given input: {arg2}",
                "error": "ValueError",
                "catchable": True
            },
            1013: {
                "response": "TypeError: `algokit` algorithm `{arg1}` expects `{arg2}` to be a function, which can not be passed to a library call yet",
                "error": "TypeError",
                "catchable": True
            },
            1014: {
                "response": "SyntaxError: Invalid argument list in `algokit.{arg1}`, {arg2}",
                "error": "SyntaxError",
                "catchable": False
            },
            
            # These are error 161 variants, continuations of error 161, the 2 digits after it are their error code.
            16101: {
                "response": "SSESyntaxError: No valid SSE named `{arg1}`",
                "error": "SSESyntaxError",
                "catchable": False
            },
        }
        # this is a file that contains each error codes and outputs.
    
    def _build_response(self, code, arg1=None, arg2=None, arg3=None):
        # formats the error message text of an error code with its arguments
        if arg1 is None and arg2 is None:
            return self.meta[code]["response"]
        elif arg2 is None and arg3 is None and "{arg1}" in self.meta[code]["response"]:
            return self.meta[code]["response"].format(arg1=arg1)
        elif arg3 is None and "{arg1}" in self.meta[code]["response"] and "{arg2}" in self.meta[code]["response"]:
            return self.meta[code]["response"].format(arg1=arg1, arg2=arg2)
        return self.meta[code]["response"].format(arg1=arg1, arg2=arg2, arg3=arg3)

    def snapshot(self, code, message=None, arg1=None, arg2=None, arg3=None):
        # freezes everything needed to print an error's traceback later on, because by the time
        # an unhandled error is reported (end of a try/catch chain) the pointers have moved on.
        # `message` overrides the standard response text (used by `throw`, which has its own text)
        try:
            line = self.Instructions[self.cnt]
        except Exception:
            line = ""
        return {
            "code": code,
            "name": self.meta[code]["error"] if code in self.meta else None,
            "message": message if message is not None else self._build_response(code, arg1, arg2, arg3),
            "traceback": dict(self.traceback),
            "og_c": self.og_c,
            "line": line,
        }

    def throw_snapshot(self, name, output):
        # same as snapshot(), but for a user `throw`, which has no error code and its own message
        try:
            line = self.Instructions[self.cnt]
        except Exception:
            line = ""
        return {
            "code": None,
            "name": name,
            "message": f"{name}: {output}",
            "traceback": dict(self.traceback),
            "og_c": self.og_c,
            "line": line,
            "show_code": False,
        }

    def emit(self, err, show_code=True):
        # prints (or raises for external API access) a frozen error snapshot in the standard format
        if self.cause_raise:
            raise VeylInternalSystemError(f"[Error type: {err['name']}] [Error code: {err['code']}]\nThis is an built in error handling for python, only run by an external API access")
        file_path = f"{self.path / Path(self.file_name).with_suffix(self.file_extension)}"
        print("\033[31mTraceback(most_recent_call_back):\033[0m")
        i = "<module>"
        for i in err["traceback"]:
            print(f"    TB - [ File `<{file_path}>` line: {err['traceback'][i]}, in {i} ],")
        print(f"    TB - [ File `<{file_path}>` TB found > line [{err['og_c']}]: {err['line']} in {i} ]")
        print()
        print(err["message"])
        if show_code:
            print("EC", err["code"])

    def flush_pending(self):
        # reports the error that a try block swallowed but no catch of the chain handled
        err = self.__dict__.get("pending_error")
        self.pending_error = None
        if err is not None:
            self.emit(err, show_code=err.get("show_code", True))

    def stderr(self, code, arg1=None, arg2=None, arg3=None):
        # code: error code based on what error type it is
        # arg1: what argument is needed in response
        # arg2: secondary argument (None if not needed based on error)
        
        # all arguments used MUST be arg1 and arg2 aswell, misspelled variables throws out an error aswell
        if not self.attempt or self.attempt and not self.meta[code]["catchable"]:
            self.emit(self.snapshot(code, None, arg1, arg2, arg3))
        elif self.__dict__.get("pending_error") is None:
            # inside a try: stay silent for now, but remember the first error so it can still
            # be reported in the standard format if none of the catch blocks handle it
            self.pending_error = self.snapshot(code, None, arg1, arg2, arg3)
        self.Errors[self.meta[code]["error"]] = True

        return self.Errors
